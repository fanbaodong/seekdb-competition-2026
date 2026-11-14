#pragma once
#include <cstddef>
#include <cstdint>
#include <optional>
#include <string_view>
#ifdef __SSE2__
#include <emmintrin.h>
#endif

namespace request_fastpath {
struct SqlSpan { size_t begin,end; };
inline bool whitespace(char c){return c==' '||c=='\t'||c=='\r'||c=='\n';}
inline void skip_space(std::string_view line,size_t& pos){while(pos<line.size()&&whitespace(line[pos]))++pos;}

// Return an unescaped ASCII JSON string's closing quote. Every byte before
// that quote must be >=0x20 and <0x80. A backslash, control byte or UTF-8 byte
// declines the fast path; the original parser decides validity and diagnostics.
inline std::optional<size_t> ascii_end(std::string_view line,size_t start,size_t limit){
 size_t pos=start;const size_t end=limit<line.size()-start?start+limit:line.size();
#ifdef __SSE2__
 const __m128i controls=_mm_set1_epi8(32),quote=_mm_set1_epi8('"'),escape=_mm_set1_epi8('\\');
 while(end-pos>=16){
  const __m128i bytes=_mm_loadu_si128(reinterpret_cast<const __m128i*>(line.data()+pos));
  // Signed comparison also catches every byte >=0x80, which is negative here.
  const __m128i special=_mm_or_si128(_mm_cmplt_epi8(bytes,controls),_mm_or_si128(_mm_cmpeq_epi8(bytes,quote),_mm_cmpeq_epi8(bytes,escape)));
  const unsigned mask=static_cast<unsigned>(_mm_movemask_epi8(special));
  if(mask){pos+=static_cast<size_t>(__builtin_ctz(mask));return line[pos]=='"'?std::optional<size_t>(pos):std::nullopt;}
  pos+=16;
 }
#endif
 for(;pos<end;++pos){const unsigned char c=static_cast<unsigned char>(line[pos]);if(c=='"')return pos;if(c=='\\'||c<32||c>=128)return std::nullopt;}
 return std::nullopt;
}

// Establish the SQL value's top-level ownership before borrowing it. This is
// deliberately an admission scanner, NOT a replacement JSON validator. Only
// four known scalar-valued keys are admitted; every other shape falls back.
inline std::optional<SqlSpan> find_ascii_sql(std::string_view line){
 if(line.size()<1024)return std::nullopt;
 size_t pos=0;skip_space(line,pos);if(pos==line.size()||line[pos++]!='{')return std::nullopt;
 unsigned seen=0;std::optional<SqlSpan> sql;
 for(;;){
  skip_space(line,pos);if(pos==line.size()||line[pos++]!='"')return std::nullopt;
  const size_t key_start=pos;const auto key_end=ascii_end(line,pos,32);if(!key_end)return std::nullopt;
  const auto key=line.substr(key_start,*key_end-key_start);unsigned bit=0;
  if(key=="id")bit=1;else if(key=="op")bit=2;else if(key=="sql")bit=4;else if(key=="search_mode")bit=8;else return std::nullopt;
  if(seen&bit)return std::nullopt;seen|=bit;pos=*key_end+1;
  skip_space(line,pos);if(pos==line.size()||line[pos++]!=':')return std::nullopt;skip_space(line,pos);if(pos==line.size())return std::nullopt;
  if(bit==4){
   if(line[pos++]!='"')return std::nullopt;
   const size_t begin=pos;const auto close=ascii_end(line,pos,line.size()-pos);
   if(!close||*close-begin<1024)return std::nullopt;
   sql=SqlSpan{begin,*close};pos=*close+1;
  }else if(line[pos]=='"'){
   const auto close=ascii_end(line,++pos,128);if(!close)return std::nullopt;pos=*close+1;
  }else{
   const size_t begin=pos;
   while(pos<line.size()&&line[pos]!=','&&line[pos]!='}'){
    const unsigned char c=static_cast<unsigned char>(line[pos]);
    if(pos-begin>=128||c>=128||c=='"'||c=='\\'||c=='{'||c=='['||c==']'||(c<32&&!whitespace(char(c))))return std::nullopt;
    ++pos;
   }
   if(pos==begin)return std::nullopt;
  }
  skip_space(line,pos);if(pos==line.size())return std::nullopt;
  const char next=line[pos++];
  if(next=='}'){skip_space(line,pos);return pos==line.size()?sql:std::nullopt;}
  if(next!=',')return std::nullopt;
 }
}
}
