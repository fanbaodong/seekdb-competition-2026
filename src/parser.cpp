#include "../third_party/fast_float/fast_float.h"
#include "db.hpp"

#include <algorithm>
#include <cerrno>
#include <charconv>
#include <cmath>
#include <cstdlib>
#include <string_view>
#include <unordered_set>

namespace mvdb {
namespace {

// This is the local SQL grammar, independent of the as-yet unpublished wire
// protocol. A statement must consume the whole input: no unsupported suffix can
// silently turn a failed statement into a successful data modification.
enum class Kind { Word, Identifier, String, Number, Symbol, End };
struct Token { Kind kind; std::string text; size_t position; std::string_view borrowed{}; };

bool ascii_alpha(char c) {
  return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z');
}
bool ascii_digit(char c) { return c >= '0' && c <= '9'; }
bool space(char c) {
  return c == ' ' || c == '\t' || c == '\r' || c == '\n' || c == '\f' || c == '\v';
}
std::string lower(std::string s) {
  for (char& c : s) if (c >= 'A' && c <= 'Z') c += 'a' - 'A';
  return s;
}
[[noreturn]] void fail(const std::string& message, size_t position) {
  throw Error("SYNTAX", message + " at byte " + std::to_string(position));
}

class Lexer {
 public:
  explicit Lexer(std::string_view input) : input(input) {}
  void borrow_insert_strings() { borrow_strings=true; }
  Token next() {
    skip();
    const size_t start = pos;
    if (pos == input.size()) return {Kind::End, {}, pos};
    char c = input[pos++];
    if (c == '\'' || c == '`' || c == '"') {
      // Fast path for an ordinary quoted span (notably a long vector literal).
      // Escaped/doubled delimiters retain the original linear scanner below;
      // repeatedly searching the remaining suffix at every escape is quadratic.
      const size_t closing = input.find(c, pos);
      const size_t escape = c == '\'' ? input.substr(pos, closing == std::string_view::npos ? closing : closing-pos).find('\\') : std::string_view::npos;
      if (closing != std::string_view::npos && escape == std::string_view::npos &&
          (closing+1 == input.size() || input[closing+1] != c)) {
        if (borrow_strings && c == '\'' && closing-pos >= 64) {
          const auto view=input.substr(pos,closing-pos);pos=closing+1;
          return {Kind::String,{},start,view};
        }
        std::string value(input.substr(pos, closing-pos));
        pos = closing+1;
        return {c == '\'' ? Kind::String : Kind::Identifier, std::move(value), start};
      }
      std::string value;
      while (pos < input.size()) {
        const char ch = input[pos++];
        if (ch == c) {
          if (pos < input.size() && input[pos] == c) { value += c; ++pos; continue; }
          return {c == '\'' ? Kind::String : Kind::Identifier, std::move(value), start};
        }
        // SQL strings use doubled quotes; common MySQL escapes are accepted as
        // well. Quoted identifiers only use the doubled delimiter escape.
        if (ch == '\\' && c == '\'') {
          if (pos == input.size()) fail("unterminated string escape", start);
          const char escaped = input[pos++];
          switch (escaped) {
            case '0': value += '\0'; break;
            case 'n': value += '\n'; break;
            case 'r': value += '\r'; break;
            case 't': value += '\t'; break;
            case 'b': value += '\b'; break;
            case 'Z': value += '\x1a'; break;
            case '%': case '_': value += '\\'; value += escaped; break;
            default: value += escaped; break;
          }
        } else value += ch;
      }
      fail("unterminated quoted token", start);
    }
    if (ascii_alpha(c) || c == '_' || static_cast<unsigned char>(c) >= 128) {
      while (pos < input.size()) {
        char n = input[pos];
        if (!(ascii_alpha(n) || ascii_digit(n) || n == '_' || n == '$' ||
              static_cast<unsigned char>(n) >= 128)) break;
        ++pos;
      }
      return {Kind::Word, lower(std::string(input.substr(start, pos-start))), start};
    }
    if (ascii_digit(c) || (c == '.' && pos < input.size() && ascii_digit(input[pos]))) {
      while (pos < input.size() && ascii_digit(input[pos])) ++pos;
      if (c != '.' && pos < input.size() && input[pos] == '.') {
        ++pos;
        while (pos < input.size() && ascii_digit(input[pos])) ++pos;
      }
      if (pos < input.size() && (input[pos] == 'e' || input[pos] == 'E')) {
        ++pos;
        if (pos < input.size() && (input[pos] == '+' || input[pos] == '-')) ++pos;
        const auto digits = pos;
        while (pos < input.size() && ascii_digit(input[pos])) ++pos;
        if (digits == pos) fail("missing exponent digits", start);
      }
      return {Kind::Number, std::string(input.substr(start,pos-start)), start};
    }
    std::string symbol(1,c);
    if ((c == '<' || c == '>' || c == '!') && pos < input.size() && input[pos] == '=')
      symbol += input[pos++];
    else if (c == '<' && pos < input.size() && input[pos] == '>') symbol += input[pos++];
    return {Kind::Symbol, std::move(symbol), start};
  }
 private:
  std::string_view input;
  bool borrow_strings=false;
  size_t pos=0;
  void skip() {
    for (;;) {
      while (pos < input.size() && space(input[pos])) ++pos;
      if (pos+1 < input.size() && input[pos]=='-' && input[pos+1]=='-') {
        pos += 2;
        while (pos < input.size() && input[pos]!='\n') ++pos;
      } else if (pos+1 < input.size() && input[pos]=='/' && input[pos+1]=='*') {
        const size_t start=pos;
        pos+=2;
        while (pos+1 < input.size() && !(input[pos]=='*' && input[pos+1]=='/')) ++pos;
        if (pos+1 >= input.size()) fail("unterminated comment", start);
        pos+=2;
      } else return;
    }
  }
};

class Parser {
 public:
  explicit Parser(std::string_view sql) : lexer(sql), token(lexer.next()) {}
  Statement parse() {
    Statement result;
    if (take("create")) result=create();
    else if (take("insert")) result=insert();
    else if (take("select")) result=select();
    else if (take("update")) result=update();
    else if (take("delete")) result=remove();
    else if (take("begin")) { if (!take("transaction")) take("work"); result=Begin{}; }
    else if (take("start")) { expect("transaction"); result=Begin{}; }
    else if (take("commit")) { take("work"); result=Commit{}; }
    else if (take("rollback")) { take("work"); result=Rollback{}; }
    else fail("unsupported or missing SQL statement", token.position);
    take(";");
    if (token.kind != Kind::End) fail("unexpected trailing SQL", token.position);
    return result;
  }
  ImmediateStatement parse_immediate() {
    if (!is("insert")) return parse();
    advance(); // The next token is INTO, before any value can be borrowed.
    lexer.borrow_insert_strings();
    BorrowedInsert result=insert_borrowed();
    take(";");
    if (token.kind != Kind::End) fail("unexpected trailing SQL",token.position);
    return result;
  }
  std::vector<float> vector(bool allow_string=true) {
    if (allow_string && token.kind==Kind::String) {
      std::string contents=std::move(token.text);
      advance();
      {
        std::vector<float> direct;
        if (plain_vector(contents,direct)) return direct;
      }
      Parser nested(contents);
      auto values=nested.vector(false);
      if (nested.token.kind != Kind::End) fail("trailing vector literal content",nested.token.position);
      return values;
    }
    expect("[");
    std::vector<float> values;
    if (!take("]")) {
      do {
        const auto start=token.position;
        const auto text=number();
        const double value=real(text, start);
        const float narrowed=static_cast<float>(value);
        if (!std::isfinite(narrowed)) throw Error("INVALID_VALUE", "vector element overflows float32");
        values.push_back(narrowed);
      } while (take(","));
      expect("]");
    }
    return values;
  }
 private:
  // Ordinary numeric vectors need no token/string allocation per coordinate.
  // Any uncommon syntax or conversion boundary goes through the original parser,
  // preserving comments, separated unary signs and existing error behavior.
  static bool plain_vector(const std::string& text,std::vector<float>& values) {
    const char* p=text.data();const char* end=p+text.size();
    auto ws=[&]{while(p<end&&space(*p))++p;};
    ws();if(p==end||*p++!='[')return false;ws();
    if(p<end&&*p==']'){++p;ws();return p==end;}
    values.reserve(std::min(size_t(256),text.size()/4));
    for(;;){
      ws();if(p==end)return false;
      if(*p=='+'){++p;if(p==end||(*p!='.'&&!ascii_digit(*p)))return false;}
      double number=0;auto parsed=fast_float::from_chars(p,end,number,fast_float::chars_format::general);
      if(parsed.ec!=std::errc{}||parsed.ptr==p||!std::isfinite(number))return false;
      float value=static_cast<float>(number);if(!std::isfinite(value))return false;
      values.push_back(value);p=parsed.ptr;ws();if(p==end)return false;
      if(*p==']'){++p;ws();return p==end;}
      if(*p++!=',')return false;
    }
  }
  Lexer lexer;
  Token token;
  size_t condition_depth=0;
  void advance() { token=lexer.next(); }
  bool is(std::string_view text) const {
    return (token.kind==Kind::Word || token.kind==Kind::Symbol) && token.text==text;
  }
  bool take(std::string_view text) { if (!is(text)) return false; advance(); return true; }
  void expect(std::string_view text) {
    if (!take(text)) fail("expected '"+std::string(text)+"'", token.position);
  }
  std::string identifier() {
    if (token.kind != Kind::Word && token.kind != Kind::Identifier)
      fail("expected identifier", token.position);
    if (token.text.empty()) fail("empty identifier", token.position);
    auto name=std::move(token.text); advance(); return name;
  }
  std::string number() {
    std::string sign;
    if (take("-")) sign="-"; else take("+");
    if (token.kind != Kind::Number) fail("expected finite numeric literal", token.position);
    auto result=sign+token.text; advance(); return result;
  }
  static double real(const std::string& text,size_t position) {
    double result=0;
    const char* begin=text.data();if(!text.empty()&&*begin=='+')++begin;
    auto parsed=std::from_chars(begin,text.data()+text.size(),result,std::chars_format::general);
    if(parsed.ec==std::errc::result_out_of_range){
      // Keep the previous finite subnormal/underflow behavior at the extremes.
      char* end=nullptr;result=std::strtod(text.c_str(),&end);
      if(end!=text.data()+text.size()||!std::isfinite(result))
        throw Error("INVALID_VALUE", "nonfinite or overflowing number at byte "+std::to_string(position));
      return result;
    }
    if (parsed.ec!=std::errc{} || parsed.ptr!=text.data()+text.size() || !std::isfinite(result))
      throw Error("INVALID_VALUE", "nonfinite or overflowing number at byte "+std::to_string(position));
    return result;
  }
  size_t unsigned_integer(bool positive=false) {
    if (token.kind != Kind::Number || token.text.find_first_of(".eE")!=std::string::npos)
      fail("expected unsigned integer",token.position);
    size_t result=0;
    auto parsed=std::from_chars(token.text.data(),token.text.data()+token.text.size(),result);
    if (parsed.ec!=std::errc{} || parsed.ptr!=token.text.data()+token.text.size() || (positive && result==0))
      throw Error("INVALID_VALUE", "invalid size or limit");
    advance(); return result;
  }
  Value literal() {
    if (token.kind==Kind::String) { auto text=std::move(token.text); advance(); return text; }
    if (is("[")) return vector();
    const auto position=token.position;
    const auto text=number();
    if (text.find_first_of(".eE")==std::string::npos) {
      int64_t value;
      const auto parsed=std::from_chars(text.data(),text.data()+text.size(),value);
      if (parsed.ec!=std::errc{} || parsed.ptr!=text.data()+text.size())
        throw Error("INVALID_VALUE", "BIGINT literal out of range");
      return value;
    }
    return real(text,position);
  }
  Expr expression() {
    Expr e;
    if (take("l2_distance")) {
      e.distance=true; expect("("); e.column=identifier(); expect(",");
      e.query=vector(); expect(")");
    } else e.column=identifier();
    return e;
  }
  void conditions(std::vector<Predicate>& where) {
    condition(where);
    while (take("and")) condition(where);
  }
  void condition(std::vector<Predicate>& where) {
    if (take("(")) {
      if (++condition_depth > 128) fail("condition nesting exceeds 128", token.position);
      conditions(where); expect(")"); --condition_depth; return;
    }
    Predicate p;
    p.column=identifier();
    if (!(is("=") || is("<") || is("<=") || is(">") || is(">=")))
      fail("unsupported or missing comparison operator",token.position);
    p.op=token.text; advance(); p.value=literal();
    where.push_back(std::move(p));
  }
  Statement create() {
    if (take("vector")) {
      expect("index"); CreateIndex index;
      index.name=identifier(); expect("on"); index.table=identifier();
      expect("("); index.column=identifier(); expect(")"); return index;
    }
    expect("table"); Create result;
    result.table=identifier(); expect("(");
    std::string tablePrimary;
    std::unordered_set<std::string> names;
    do {
      if (take("primary")) {
        if (!tablePrimary.empty()) throw Error("SYNTAX", "multiple PRIMARY KEY constraints");
        expect("key"); expect("("); tablePrimary=identifier(); expect(")");
        continue;
      }
      Column c; c.name=identifier();
      if (!names.insert(c.name).second) throw Error("SYNTAX", "duplicate column");
      if (take("bigint")) c.type=Type::Integer;
      else if (take("varchar")) { c.type=Type::Text; expect("("); c.width=unsigned_integer(true); expect(")"); }
      else if (take("vector")) { c.type=Type::Vector; expect("("); c.width=unsigned_integer(true); expect(")"); }
      else fail("unsupported column type", token.position);
      bool notNull=false;
      for (;;) {
        if (take("primary")) {
          if (c.primary) throw Error("SYNTAX", "duplicate PRIMARY KEY clause");
          expect("key"); c.primary=true;
        } else if (take("not")) {
          if (notNull) throw Error("SYNTAX", "duplicate NOT NULL clause");
          expect("null"); notNull=true;
        } else break;
      }
      result.columns.push_back(std::move(c));
    } while (take(","));
    expect(")");
    if (!tablePrimary.empty()) {
      bool found=false;
      for (auto& c: result.columns) if(c.name==tablePrimary) {
        if (c.primary) throw Error("SYNTAX", "duplicate PRIMARY KEY declaration");
        c.primary=true; found=true;
      }
      if (!found) throw Error("SYNTAX", "PRIMARY KEY names an unknown column");
    }
    size_t primaries=0, vectors=0;
    for (const auto& c:result.columns) {
      if (c.primary) {
        ++primaries;
        if(c.type!=Type::Integer) throw Error("SYNTAX", "PRIMARY KEY must be BIGINT");
      }
      if(c.type==Type::Vector) ++vectors;
    }
    if (primaries!=1 || vectors>1) throw Error("SYNTAX", "expected one BIGINT PRIMARY KEY and at most one VECTOR column");
    return result;
  }
  BorrowedInsert insert_borrowed() {
    expect("into"); BorrowedInsert result; result.table=identifier();
    if(take("(")) {
      std::unordered_set<std::string> names;
      do {
        auto name=identifier();
        if(!names.insert(name).second) throw Error("SYNTAX", "duplicate INSERT column");
        result.columns.push_back(std::move(name));
      } while(take(","));
      expect(")");
    }
    expect("values");
    do {
      expect("("); InsertInputRow row;
      do {
        if(token.kind==Kind::String && !token.borrowed.empty()) {
          row.emplace_back(BorrowedText{token.borrowed});advance();
        } else row.emplace_back(literal());
      } while(take(","));
      expect(")");result.rows.push_back(std::move(row));
    } while(take(","));
    return result;
  }
  Insert insert() {
    expect("into"); Insert result; result.table=identifier();
    if(take("(")) {
      std::unordered_set<std::string> names;
      do {
        auto name=identifier();
        if(!names.insert(name).second) throw Error("SYNTAX", "duplicate INSERT column");
        result.columns.push_back(std::move(name));
      } while(take(","));
      expect(")");
    }
    expect("values");
    do {
      expect("("); Row row;
      do { row.push_back(literal()); } while(take(","));
      expect(")"); result.rows.push_back(std::move(row));
    } while(take(","));
    return result;
  }
  Select select() {
    Select result;
    if(take("*")) result.star=true;
    else {
      std::unordered_set<std::string> aliases;
      do {
        auto e=expression();
        if(take("as")) e.alias=identifier();
        else if((token.kind==Kind::Word && !is("from")) || token.kind==Kind::Identifier)
          e.alias=identifier();
        if (!e.alias.empty() && !aliases.insert(e.alias).second)
          throw Error("SYNTAX", "duplicate projection alias");
        result.projection.push_back(std::move(e));
      } while(take(","));
    }
    expect("from"); result.table=identifier();
    if(take("where")) conditions(result.where);
    if(take("order")) {
      expect("by"); result.ordered=true; result.order=expression();
      if(!result.order.distance) for(const auto& p:result.projection)
        if(!p.alias.empty() && p.alias==result.order.column) { result.order=p; break; }
      if(take("desc")) result.descending=true; else take("asc");
    }
    if(take("limit")) result.limit=unsigned_integer();
    return result;
  }
  Update update() {
    Update result; result.table=identifier(); expect("set");
    std::unordered_set<std::string> names;
    do {
      auto name=identifier();
      if(!names.insert(name).second) throw Error("SYNTAX", "duplicate UPDATE assignment");
      expect("="); result.assignments.emplace_back(std::move(name),literal());
    } while(take(","));
    if(take("where")) conditions(result.where);
    return result;
  }
  Delete remove() {
    expect("from"); Delete result; result.table=identifier();
    if(take("where")) conditions(result.where);
    return result;
  }
};
} // namespace

Statement parse_sql(const std::string& sql) { return Parser(sql).parse(); }
ImmediateStatement parse_sql_for_immediate_execution(const std::string& sql) { return Parser(sql).parse_immediate(); }
ImmediateStatement parse_sql_view_for_immediate_execution(std::string_view sql) { return Parser(sql).parse_immediate(); }
} // namespace mvdb
