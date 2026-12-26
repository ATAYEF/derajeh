import json
from inspect import iscoroutinefunction

from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, Response
from starlette.routing import Route


def validation_error(source, field, value, message, code):
    raise HTTPException(422, detail=[{
        "loc": [source, field] if field is not None else [source],
        "msg": message, "type": code, "input": value,
    }])


def integer(value, source, field):
    try:
        return int(value)
    except ValueError:
        validation_error(source, field, value, "Input should be a valid integer", "int_parsing")


def endpoint_route(path, method, handler, *, integer_path=(), query=None, json_body=False):
    asynchronous = iscoroutinefunction(handler)

    async def endpoint(request):
        arguments = dict(request.path_params)
        for field in integer_path:
            arguments[field] = integer(arguments[field], "path", field)
        for field, default in (query or {}).items():
            value = request.query_params.get(field)
            arguments[field] = (default if value is None else
                                integer(value, "query", field) if isinstance(default, int) else value)
        if json_body:
            raw = await request.body()
            if not raw:
                validation_error("body", None, None, "Field required", "missing")
            try:
                body = json.loads(raw)
            except (ValueError, UnicodeError):
                validation_error("body", None, None, "Invalid JSON", "json_invalid")
            if not isinstance(body, dict):
                validation_error("body", None, None, "Input should be a valid dictionary", "dict_type")
            arguments["body"] = body
        if asynchronous:
            result = await handler(request, **arguments)
        else:
            result = await run_in_threadpool(handler, request, **arguments)
        return result if isinstance(result, Response) else JSONResponse(result)

    return Route(path, endpoint, methods=[method], name=handler.__name__)


async def http_error(request, exc):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)
