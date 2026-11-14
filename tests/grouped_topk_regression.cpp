// Exact-output regression through the public Engine API. No instrumentation.
// Example: g++ -std=c++17 -O3 -Isrc tests/grouped_topk_regression.cpp
//          src/engine.cpp src/parser.cpp -o grouped_topk_regression
#include "db.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <filesystem>
#include <iostream>
#include <random>

using namespace mvdb;
namespace {
size_t assertions = 0;
void check(bool value, const char* message) {
    ++assertions;
    if (!value) throw std::runtime_error(message);
}
struct Model {
    int64_t id, group, other;
    std::string text;
    std::vector<float> vector;
};

Select query() {
    Select q;
    q.table = "records";
    q.projection = {{"id", false, {}, {}},
                    {"embedding", true, std::vector<float>(33, 0), "distance"}};
    q.ordered = true;
    q.order = q.projection[1];
    q.limit = 10;
    return q;
}

// Dyadic generated coordinates make the small 33-dimensional oracle exact before
// sqrt; long double is independent of the implementation's scan/index path.
void verify(Engine& db, const std::vector<Model>& model, const Select& q, int repeat = 2) {
    std::vector<std::pair<long double, int64_t>> truth;
    for (const auto& row : model) {
        bool match = true;
        for (const auto& predicate : q.where) {
            int cmp;
            if (predicate.column == "tag_text") {
                cmp = row.text.compare(std::get<std::string>(predicate.value));
            } else {
                int64_t a = predicate.column == "id" ? row.id
                            : predicate.column == "segment" ? row.group : row.other;
                int64_t b = std::get<int64_t>(predicate.value);
                cmp = (a > b) - (a < b);
            }
            const auto& op = predicate.op;
            match = match && (op == "=" ? cmp == 0 : op == "!=" ? cmp != 0
                : op == ">" ? cmp > 0 : op == "<" ? cmp < 0
                : op == ">=" ? cmp >= 0 : cmp <= 0);
        }
        if (!match) continue;
        long double distance = 0;
        for (size_t j = 0; j < row.vector.size(); ++j) {
            long double delta = static_cast<long double>(row.vector[j]) - q.order.query[j];
            distance += delta * delta;
        }
        truth.emplace_back(distance, row.id);
    }
    std::sort(truth.begin(), truth.end(), [&](const auto& a, const auto& b) {
        if (a.first == b.first) return a.second < b.second;
        return q.descending ? a.first > b.first : a.first < b.first;
    });
    truth.resize(std::min(truth.size(), q.limit));
    for (int r = 0; r < repeat; ++r) {
        const auto got = db.execute(q);
        check(got.rows.size() == truth.size(), "row count");
        for (size_t i = 0; i < truth.size(); ++i) {
            check(std::get<int64_t>(got.rows[i][0]) == truth[i].second, "exact id/order");
            long double expected = std::sqrt(truth[i].first);
            check(std::abs(std::get<double>(got.rows[i][1]) - expected)
                  < 1e-10L * std::max(1.0L, expected), "distance");
        }
    }
}

void run(const std::filesystem::path& path, bool text_group, bool high_cardinality) {
    std::vector<Model> model;
    std::mt19937 gen(text_group ? 81971 : 54673);
    const std::vector<int64_t> groups = {INT64_MIN, -5, 0, INT64_MAX};
    const std::vector<std::string> texts = {"", std::string("a\0z", 3), "ASCII", "汉字", std::string(1024, 'q')};
    auto q = query();
    {
        Engine db(path.string());
        db.execute(Create{"records", {
            {"id", Type::Integer, 0, true}, {"segment", Type::Integer, 0, false},
            {"tag_text", Type::Text, 2048, false}, {"other_col", Type::Integer, 0, false},
            {"embedding", Type::Vector, 33, false}}});
        Insert insert;
        insert.table = "records";
        const size_t n = high_cardinality ? 3000 : 513;
        for (size_t i = 0; i < n; ++i) {
            Model m;
            m.id = int64_t(n - i);
            m.group = high_cardinality ? int64_t(i) : groups[i % groups.size()];
            m.text = texts[i % texts.size()];
            m.other = int64_t(i % 3);
            m.vector.resize(33);
            for (auto& value : m.vector) value = float(int(gen() % 129) - 64) / 32;
            if (i % 41 == 0) m.vector.assign(33, 0);
            insert.rows.push_back({m.id, m.group, m.text, m.other, m.vector});
            model.push_back(m);
        }
        db.execute(insert);
        verify(db, model, q);
        q.where = text_group ? std::vector<Predicate>{{"tag_text", "=", std::string("ASCII")}}
                             : std::vector<Predicate>{{"segment", "=", int64_t(0)}};
        verify(db, model, q);
        if (text_group) {
            for (const auto& value : texts) { q.where = {{"tag_text", "=", value}}; verify(db, model, q); }
            q.where = {{"tag_text", "=", std::string(3000, 'x')}};
        } else {
            for (int64_t value : groups) { q.where = {{"segment", "=", value}}; verify(db, model, q); }
            q.where = {{"segment", "=", int64_t(99)}};
        }
        verify(db, model, q);
        q.where.clear(); verify(db, model, q);
        q.where = {{"other_col", "=", int64_t(1)}}; verify(db, model, q);
        q.where = {{"segment", "=", model[0].group}, {"other_col", "=", model[0].other}}; verify(db, model, q);
        q.where = {{"segment", ">", int64_t(-6)}}; verify(db, model, q);
        q.where = {{"tag_text", "<", std::string("ASCII")}}; verify(db, model, q);
        q.where = {{"id", "=", model[3].id}}; verify(db, model, q);
        q.where.clear(); q.descending = true; verify(db, model, q); q.descending = false;
        q.order.query.assign(33, 1000); q.projection[1].query = q.order.query; verify(db, model, q);
        q = query();

        const auto saved = model;
        db.execute(Begin{});
        db.execute(Update{"records", {{"embedding", std::vector<float>(33, 0)},
            {"segment", int64_t(22)}, {"tag_text", std::string("new")}}, {{"id", "=", model[10].id}}});
        model[10].vector.assign(33, 0); model[10].group = 22; model[10].text = "new";
        q.where = text_group ? std::vector<Predicate>{{"tag_text", "=", std::string("new")}}
                             : std::vector<Predicate>{{"segment", "=", int64_t(22)}};
        verify(db, model, q);
        db.execute(Rollback{}); model = saved; verify(db, model, q);
        q.where.clear(); verify(db, model, q);

        db.execute(Begin{});
        try {
            db.execute(Insert{"records", {}, {
                {int64_t(99999), int64_t(22), std::string("new"), int64_t(1), std::vector<float>(33, 0)},
                {model[0].id, int64_t(22), std::string("new"), int64_t(1), std::vector<float>(33, 0)}}});
            check(false, "duplicate accepted");
        } catch (const Error& e) { check(e.code == "DUPLICATE_KEY", "unexpected error"); }
        verify(db, model, q); db.execute(Commit{});
        db.execute(Begin{});
        db.execute(Delete{"records", {{"id", "=", model.back().id}}});
        model.pop_back(); verify(db, model, q);
        db.execute(Rollback{}); model = saved; verify(db, model, q);
    }
    Engine reopened(path.string());
    verify(reopened, model, q);
    q.where = text_group ? std::vector<Predicate>{{"tag_text", "=", std::string("ASCII")}}
                         : std::vector<Predicate>{{"segment", "=", int64_t(0)}};
    verify(reopened, model, q);
}
} // namespace

int main(int argc, char** argv) {
    try {
        std::filesystem::path base = std::filesystem::temp_directory_path();
        if (argc == 3 && std::string(argv[1]) == "--data-root") base = argv[2];
        else if (argc != 1) throw std::runtime_error("usage: grouped_topk_regression [--data-root DIRECTORY]");
        std::filesystem::create_directories(base);
        const auto stamp = std::chrono::steady_clock::now().time_since_epoch().count();
        const auto root = base / ("mvdb-grouped-topk-" + std::to_string(stamp) + "-" + std::to_string(std::random_device{}()));
        if (!std::filesystem::create_directory(root)) throw std::runtime_error("test directory already exists");
        run(root / "integer", false, false);
        run(root / "text", true, false);
        run(root / "cardinality", false, true);
        std::cout << "GROUPED_TOPK_REGRESSION passed=true assertions=" << assertions
                  << " data_root=" << root.string() << '\n';
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
