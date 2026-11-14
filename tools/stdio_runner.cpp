// Official MiniVectorDB JSONL transport, as specified in STDIO_PROTOCOL.md.
// Storage and SQL execution remain in the independent Engine implementation.
#include "db.hpp"
#include "request_fastpath.hpp"
#include "bounded_stdin_wait.hpp"
#include "nlohmann/json.hpp"

#include <cmath>
#include <csignal>
#include <iostream>
#include <memory>
#include <string>
#include <unordered_set>
#include <vector>

namespace {
using Json = nlohmann::json;

Json strict_request(const std::string& line) {
  std::vector<std::unordered_set<std::string>> keys;
  auto callback = [&](int depth, Json::parse_event_t event, Json& item) {
    if (depth > 128) throw mvdb::Error("INVALID_JSON", "JSON nesting is too deep");
    if (event == Json::parse_event_t::object_start) keys.emplace_back();
    else if (event == Json::parse_event_t::object_end) keys.pop_back();
    else if (event == Json::parse_event_t::key) {
      if (keys.empty() || !keys.back().insert(item.get<std::string>()).second)
        throw mvdb::Error("INVALID_JSON", "duplicate JSON object key");
    }
    return true;
  };
  // The parser rejects malformed UTF-8, NaN/Infinity and trailing content.
  return Json::parse(line, callback);
}


// SQL ownership stays with the current input line. Returning Json by value does
// not affect the view, because it never points into that Json or an envelope.
Json strict_request_borrowed(const std::string& line,std::string_view& sql,bool& borrowed) {
  borrowed=false;sql={};
  if(const auto span=request_fastpath::find_ascii_sql(line)) {
    std::string envelope;
    envelope.reserve(line.size()-(span->end-span->begin));
    envelope.append(line.data(),span->begin);
    envelope.append(line.data()+span->end,line.size()-span->end);
    try {
      Json request=strict_request(envelope);
      sql=std::string_view(line).substr(span->begin,span->end-span->begin);
      borrowed=true;
      return request;
    } catch(const mvdb::Error&) {
      // Reparse original bytes to preserve the existing code, position and ID.
    } catch(const Json::exception&) {
    }
  }
  return strict_request(line);
}

void flush_line() {
  std::cout.put('\n');
  std::cout.flush();
  if (!std::cout) throw std::runtime_error("writing stdout failed");
}

void emit(const Json& response) {
  // Error messages can contain invalid input excerpts; replacement only affects
  // such diagnostic text. Valid engine data is checked before serialization.
  std::cout << response.dump(-1, ' ', false, Json::error_handler_t::replace);
  flush_line();
}

void emit_error(const Json& id, const std::string& code, const std::string& message) {
  emit(Json{{"id", id}, {"ok", false},
            {"error", {{"code", code.empty() ? "ERROR" : code}, {"message", message}}}});
}

const std::string& string_field(const Json& request, const char* name) {
  const auto it = request.find(name);
  if (it == request.end() || !it->is_string())
    throw mvdb::Error("INVALID_REQUEST", std::string(name) + " must be a string");
  return it->get_ref<const std::string&>();
}

Json row_json(const mvdb::Row& row) {
  Json result = Json::array();
  for (const auto& value : row) {
    if (const auto* integer = std::get_if<int64_t>(&value)) result.push_back(*integer);
    else if (const auto* text = std::get_if<std::string>(&value)) result.push_back(*text);
    else if (const auto* number = std::get_if<double>(&value)) {
      if (!std::isfinite(*number)) throw mvdb::Error("INVALID_VALUE", "non-finite result");
      result.push_back(*number);
    } else {
      const auto& vector = std::get<std::vector<float>>(value);
      for (float component : vector)
        if (!std::isfinite(component)) throw mvdb::Error("INVALID_VALUE", "non-finite vector result");
      result.push_back(vector);
    }
  }
  return result;
}

void close_database(std::unique_ptr<mvdb::Engine>& db) {
  if (!db) return;
  try { db->execute(mvdb::Rollback{}); }
  catch (const mvdb::Error& error) {
    // ROLLBACK outside an active transaction is the only expected exception.
    if (error.code != "TRANSACTION") throw;
  }
  db.reset();
}

void query(mvdb::Engine& db, const mvdb::Select& statement, const Json& id,
           bool& response_started) {
  bool first = true;
  db.query(statement, [&](const std::vector<std::string>& columns) {
    // Engine validates the complete query before invoking this callback.
    const std::string id_text = id.dump();
    const std::string columns_text = Json(columns).dump();
    response_started = true;
    std::cout << "{\"id\":" << id_text << ",\"ok\":true,\"columns\":"
              << columns_text << ",\"rows\":[";
  }, [&](const mvdb::Row& row) {
    const std::string encoded = row_json(row).dump();
    if (!first) std::cout.put(',');
    first = false;
    std::cout << encoded;
    if (!std::cout) throw std::runtime_error("writing query result failed");
  });
  std::cout << "]}";
  flush_line();
}
}

int main(int argc, char** argv) {
  std::string directory = "/data";
  for (int i = 1; i < argc; ++i) {
    const std::string argument = argv[i];
    if (argument == "--data" && i + 1 < argc) directory = argv[++i];
    else {
      std::cerr << "Usage: minivectordb [--data /data]\n"
                   "Default mode: official stdin/stdout JSONL protocol.\n";
      return argument == "--help" ? 0 : 2;
    }
  }
  std::signal(SIGPIPE, SIG_IGN);
  std::ios::sync_with_stdio(false);
  std::cin.tie(nullptr);
  try {
    auto db = std::make_unique<mvdb::Engine>(directory);
    // Recovery has finished before ready, and ready precedes any input read.
    emit(Json{{"type", "ready"}});
    bounded_stdin::Wait<512> input_wait;
    std::string line;
    while ((input_wait.before_read(std::cin), std::getline(std::cin, line))) {
      Json id = nullptr;
      bool response_started = false;
      try {
        std::string_view borrowed_sql;bool borrowed=false;
        const Json request = strict_request_borrowed(line,borrowed_sql,borrowed);
        if (!request.is_object()) throw mvdb::Error("INVALID_REQUEST", "request must be an object");
        if (!request.contains("id")) throw mvdb::Error("INVALID_REQUEST", "request is missing id");
        id = request.at("id");
        const std::string& operation = string_field(request, "op");
        if (operation == "shutdown") {
          close_database(db);
          emit(Json{{"id", id}, {"ok", true}});
          return 0;
        }
        if (operation != "execute") throw mvdb::Error("UNSUPPORTED_OP", "unsupported operation");
        const std::string& owned_sql = string_field(request, "sql");
        const std::string_view sql = borrowed ? borrowed_sql : std::string_view(owned_sql);
        if (request.contains("search_mode")) {
          const std::string& mode = string_field(request, "search_mode");
          if (mode != "exact" && mode != "ann")
            throw mvdb::Error("INVALID_REQUEST", "search_mode must be exact or ann");
        }
        // Exact search is also valid in ann mode: all returned rows and distances
        // are exact, and index/data/transaction visibility use the same engine.
        const auto parsed = mvdb::parse_sql_view_for_immediate_execution(sql);
        if (const auto* insert = std::get_if<mvdb::BorrowedInsert>(&parsed)) {
          const auto result = db->execute(*insert);
          emit(Json{{"id", id}, {"ok", true}, {"affected_rows", result.affected}});
          continue;
        }
        const auto& statement = std::get<mvdb::Statement>(parsed);
        if (const auto* select = std::get_if<mvdb::Select>(&statement)) {
          query(*db, *select, id, response_started);
        } else {
          const auto result = db->execute(statement);
          Json response{{"id", id}, {"ok", true}};
          if (std::holds_alternative<mvdb::Insert>(statement) ||
              std::holds_alternative<mvdb::Update>(statement) ||
              std::holds_alternative<mvdb::Delete>(statement))
            response["affected_rows"] = result.affected;
          emit(response);
        }
      } catch (const mvdb::Error& error) {
        // A late storage/output failure cannot be turned into a second response
        // after streaming has begun. Stop instead of corrupting the JSONL stream.
        if (response_started) throw;
        emit_error(id, error.code, error.what());
      } catch (const Json::exception& error) {
        if (response_started) throw;
        emit_error(id, "INVALID_JSON", error.what());
      }
    }
    if (!std::cin.eof()) throw std::runtime_error("reading stdin failed");
    close_database(db);
    return 0;
  } catch (const std::exception& error) {
    std::cerr << "MiniVectorDB: " << error.what() << '\n';
    return 1;
  }
}
