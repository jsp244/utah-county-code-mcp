"""python tests/ask.py TOOL key=value ...   Call one tool of a running server and print the answer.
   python tests/ask.py list                  Show the server instructions and tools.
Server address: COUNTYCODE_URL (default http://127.0.0.1:8096/mcp). Needs the mcp package (the server venv has it)."""
import asyncio, os, sys, time
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
async def main():
    async with streamablehttp_client(os.environ.get("COUNTYCODE_URL", "http://127.0.0.1:8096/mcp")) as (r, w, _):
        async with ClientSession(r, w) as s:
            i = await s.initialize()
            if sys.argv[1] == "list":
                print(i.instructions); print([t.name for t in (await s.list_tools()).tools]); return
            args = dict(a.split("=", 1) for a in sys.argv[2:])
            args = {k: int(v) if k in ("limit", "offset", "days") else v == "true" if v in ("true", "false") else v for k, v in args.items()}
            t = time.time(); x = await s.call_tool(sys.argv[1], args)
            print("ERROR" if x.isError else "", x.content[0].text); print(f"--- {time.time()-t:.2f} s, {len(x.content[0].text)} chars")
asyncio.run(main())
