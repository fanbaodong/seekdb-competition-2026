#pragma once
#include <cstdint>
#include <functional>
#include <limits>
#include <memory>
#include <stdexcept>
#include <string>
#include <string_view>
#include <variant>
#include <vector>

namespace mvdb {
enum class Type { Integer, Text, Vector };
using Value = std::variant<int64_t, std::string, std::vector<float>, double>;
using Row = std::vector<Value>;
struct Column { std::string name; Type type; size_t width=0; bool primary=false; };
struct Predicate { std::string column, op; Value value; };
struct Expr { std::string column; bool distance=false; std::vector<float> query; std::string alias; };
struct Create { std::string table; std::vector<Column> columns; };
struct Insert { std::string table; std::vector<std::string> columns; std::vector<Row> rows; };
// Input-only spans for immediate INSERT execution. These never enter Value,
// stored rows, predicates, cached plans, or transaction undo records.
struct BorrowedText { std::string_view text; };
using InsertInputValue = std::variant<Value, BorrowedText>;
using InsertInputRow = std::vector<InsertInputValue>;
struct BorrowedInsert { std::string table; std::vector<std::string> columns; std::vector<InsertInputRow> rows; };
struct Select { std::string table; bool star=false; std::vector<Expr> projection; std::vector<Predicate> where; bool ordered=false; Expr order; bool descending=false; size_t limit=std::numeric_limits<size_t>::max(); };
struct Update { std::string table; std::vector<std::pair<std::string,Value>> assignments; std::vector<Predicate> where; };
struct Delete { std::string table; std::vector<Predicate> where; };
struct CreateIndex { std::string name, table, column; };
struct Begin {}; struct Commit {}; struct Rollback {};
using Statement = std::variant<Create,Insert,Select,Update,Delete,CreateIndex,Begin,Commit,Rollback>;
using ImmediateStatement = std::variant<Statement, BorrowedInsert>;
struct Result { std::vector<std::string> columns; std::vector<Row> rows; uint64_t affected=0; };
struct Error : std::runtime_error { std::string code; Error(std::string c,std::string m):std::runtime_error(m),code(std::move(c)){} };
class Engine {
 public:
  explicit Engine(const std::string& directory);
  ~Engine();
  Engine(const Engine&)=delete; Engine& operator=(const Engine&)=delete;
  Result execute(const Statement& statement);
  // All input spans are consumed and normalized before return. The SQL string
  // owning those spans must remain unchanged through this call.
  Result execute(const BorrowedInsert& statement);
  // Streaming, protocol-independent query interface. The callback consumes each row
  // before the next is decoded; execute(Select) remains a materializing convenience.
  void query(const Select& statement,
             const std::function<void(const std::vector<std::string>&)>& on_columns,
             const std::function<void(const Row&)>& on_row);
 private:
  struct Impl; std::unique_ptr<Impl> impl;
};
Statement parse_sql(const std::string& sql);
// Unlike parse_sql, INSERT strings may borrow from sql. This entry point is only
// for synchronous parse-then-execute while the complete SQL request is alive.
ImmediateStatement parse_sql_for_immediate_execution(const std::string& sql);
// A view is valid only while its caller-owned request stays alive and unchanged
// through synchronous parse AND execute. No engine state retains input spans.
ImmediateStatement parse_sql_view_for_immediate_execution(std::string_view sql);
ImmediateStatement parse_sql_for_immediate_execution(std::string&& sql) = delete;
}
