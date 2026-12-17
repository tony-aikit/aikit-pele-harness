import subprocess, json, time, sys
BIN="/home/hatch/workspace/rul-mcp-wasm/target/release/rul-mcp-wasm"
p=subprocess.Popen([BIN],cwd="/home/hatch/workspace/rul-mcp-wasm",stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
def send(obj):
    p.stdin.write(json.dumps(obj)+"\n"); p.stdin.flush()
def recv():
    line=p.stdout.readline()
    return json.loads(line) if line else None
send({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"probe","version":"1.0"}}})
print("init:", json.dumps(recv())[:200])
send({"jsonrpc":"2.0","method":"notifications/initialized"})
queries=["beam deflection bending moment","shear force diagram","soil settlement bearing capacity","stress strain modulus","mean standard deviation statistics","linear regression fit","solve linear system matrix","numeric integration trapezoidal","interpolation between points","square root power exponent","sum of column values","weighted average","minimum maximum range","sort values","cumulative sum running total"]
out=[]
for i,q in enumerate(queries):
    t=time.time()
    send({"jsonrpc":"2.0","id":10+i,"method":"tools/call","params":{"name":"functions.search","arguments":{"query":q,"k":3}}})
    r=recv(); dt=(time.time()-t)*1000
    try:
        txt=r["result"]["content"][0]["text"]; res=json.loads(txt)["results"]
        top=[{"name":x["name"],"score":round(x["score"],3),"desc":x["description"][:90]} for x in res]
    except Exception as e:
        top=[{"error":str(e),"raw":json.dumps(r)[:300]}]
    out.append({"query":q,"ms":round(dt,1),"top":top})
    print(q, f"{dt:.0f}ms", [(t["name"],t["score"]) for t in top if "name" in t])
json.dump(out,open("/home/hatch/workspace/proactivity/pele-rul-fit/search-coverage.json","w"),indent=1)
p.terminate()
