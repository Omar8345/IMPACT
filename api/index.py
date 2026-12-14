from urllib.parse import parse_qsl, urlencode

from hosted_app import app as hosted_app


async def app(scope, receive, send):
    if scope["type"] == "http":
        query = parse_qsl(scope["query_string"].decode(), keep_blank_values=True)
        route = next((value for key, value in query if key == "__vercel_path"), None)
        if route:
            scope = {
                **scope,
                "path": route,
                "raw_path": route.encode(),
                "query_string": urlencode(
                    [(key, value) for key, value in query if key != "__vercel_path"]
                ).encode(),
            }
    await hosted_app(scope, receive, send)
