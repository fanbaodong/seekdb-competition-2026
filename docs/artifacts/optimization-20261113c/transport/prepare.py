import hashlib,json,subprocess,tempfile
from pathlib import Path

root=Path(__file__).resolve().parent
repo=root.parent.parent/'repo'
build=Path(tempfile.mkdtemp(prefix='mvdb-transport-r3-'))
base=(repo/'tools/stdio_runner.cpp').read_text()
direct=base.replace('#include <cmath>','#include <cmath>\n#include <charconv>')
a=direct.index('Json row_json(');b=direct.index('\nvoid close_database',a)
direct=direct[:a]+r'''
std::string row_text(const mvdb::Row& row) {
  std::string out;out.reserve(128);out.push_back('[');
  bool first=true;
  auto number=[&](auto value){
    if constexpr(std::is_floating_point_v<decltype(value)>){if(value==0&&std::signbit(value)){out+="-0.0";return;}}
    char text[128];auto result=std::to_chars(text,text+sizeof(text),value);
    if(result.ec!=std::errc{})throw mvdb::Error("INVALID_VALUE","number serialization failed");
    out.append(text,result.ptr);
  };
  for(const auto& value:row){
    if(!first)out.push_back(',');first=false;
    if(const auto* integer=std::get_if<int64_t>(&value))number(*integer);
    else if(const auto* text=std::get_if<std::string>(&value))out+=Json(*text).dump();
    else if(const auto* d=std::get_if<double>(&value)){
      if(!std::isfinite(*d))throw mvdb::Error("INVALID_VALUE","non-finite result");number(*d);
    }else{
      out.push_back('[');bool head=true;
      for(float f:std::get<std::vector<float>>(value)){
        if(!std::isfinite(f))throw mvdb::Error("INVALID_VALUE","non-finite vector result");
        if(!head)out.push_back(',');head=false;number(double(f));
      }
      out.push_back(']');
    }
  }
  out.push_back(']');return out;
}
''' + direct[b:]
direct=direct.replace('row_json(row).dump()','row_text(row)')
keys=base.replace('#include <cmath>','#include <cmath>\n#include <algorithm>')
keys=keys.replace('  std::vector<std::unordered_set<std::string>> keys;',r'''
  struct Keys {
    std::vector<std::string> small;
    std::unordered_set<std::string> large;
    bool insert(const std::string& key) {
      if(small.size()<8){
        if(std::find(small.begin(),small.end(),key)!=small.end())return false;
        small.push_back(key);return true;
      }
      if(large.empty())large.insert(small.begin(),small.end());
      return large.insert(key).second;
    }
  };
  std::vector<Keys> keys;''')
keys=keys.replace('keys.back().insert(item.get<std::string>()).second','keys.back().insert(item.get_ref<const std::string&>())')
variants={'baseline':base,'round09_direct_numbers':direct,'round10_small_keys':keys}
flags=['g++','-std=c++17','-O3','-DNDEBUG','-I'+str(repo/'src'),'-I'+str(repo/'third_party')]
for src in ('engine','parser'):
    subprocess.run(flags+['-c',str(repo/'src'/(src+'.cpp')),'-o',str(build/(src+'.o'))],check=True)
manifest={}
for name,source in variants.items():
    path=build/(name+'.cpp');path.write_text(source)
    (root/(name+'.cpp')).write_text(source)
    subprocess.run(flags+[str(path),str(build/'engine.o'),str(build/'parser.o'),'-o',str(build/name)],check=True)
    manifest[name]={'source_sha256':hashlib.sha256(source.encode()).hexdigest(),'binary_sha256':hashlib.sha256((build/name).read_bytes()).hexdigest()}
    print('BUILT '+name,flush=True)
(root/'build.json').write_text(json.dumps({'path':str(build),'variants':manifest},indent=2))
