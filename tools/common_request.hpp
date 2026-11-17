#pragma once
#include "request_fastpath.hpp"
#include "nlohmann/json.hpp"
#include <charconv>
#include <cstdint>
#include <string>
#include <string_view>

// Admission only: accept a fully checked subset of successful execute requests.
// All other requests still go through the original strict parser and validator.
namespace common_request {
struct Decoded { nlohmann::json id;std::string_view sql; };
inline bool decode(const std::string& line,Decoded& out){
 const auto span=request_fastpath::find_ascii_sql(line);if(!span)return false;
 size_t pos=0;request_fastpath::skip_space(line,pos);
 if(pos==line.size()||line[pos++]!='{')return false;
 unsigned seen=0;Decoded result;
 for(;;){
  request_fastpath::skip_space(line,pos);if(pos==line.size()||line[pos++]!='"')return false;
  const size_t first=pos;const auto close=request_fastpath::ascii_end(line,pos,32);if(!close)return false;
  const auto key=std::string_view(line).substr(first,*close-first);unsigned bit=0;
  if(key=="id")bit=1;else if(key=="op")bit=2;else if(key=="sql")bit=4;else if(key=="search_mode")bit=8;else return false;
  if(seen&bit)return false;seen|=bit;pos=*close+1;
  request_fastpath::skip_space(line,pos);if(pos==line.size()||line[pos++]!=':')return false;
  request_fastpath::skip_space(line,pos);if(pos==line.size())return false;
  if(bit==4){
   if(line[pos++]!='"'||pos!=span->begin)return false;
   result.sql=std::string_view(line).substr(span->begin,span->end-span->begin);pos=span->end+1;
  }else if(line[pos]=='"'){
   const size_t start=++pos;const auto end=request_fastpath::ascii_end(line,pos,128);if(!end)return false;
   const auto value=std::string_view(line).substr(start,*end-start);pos=*end+1;
   if(bit==1)result.id=std::string(value);
   else if(bit==2){if(value!="execute")return false;}
   else if(value!="exact"&&value!="ann")return false;
  }else{
   if(bit!=1)return false;const size_t start=pos;const bool negative=line[pos]=='-';
   if(negative&&++pos==line.size())return false;
   const size_t digit=pos;
   while(pos<line.size()&&line[pos]>='0'&&line[pos]<='9')++pos;
   if(pos==digit||(line[digit]=='0'&&pos-digit!=1))return false;
   if(negative){int64_t number=0;const auto parsed=std::from_chars(line.data()+start,line.data()+pos,number);
    if(parsed.ec!=std::errc{}||parsed.ptr!=line.data()+pos)return false;result.id=number;
   }else{uint64_t number=0;const auto parsed=std::from_chars(line.data()+start,line.data()+pos,number);
    if(parsed.ec!=std::errc{}||parsed.ptr!=line.data()+pos)return false;result.id=number;
   }
  }
  request_fastpath::skip_space(line,pos);if(pos==line.size())return false;
  const char next=line[pos++];
  if(next=='}'){
   request_fastpath::skip_space(line,pos);if(pos!=line.size()||(seen&7)!=7)return false;
   out=std::move(result);return true;
  }
  if(next!=',')return false;
 }
}
}
