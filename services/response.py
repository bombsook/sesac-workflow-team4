from concurrent.futures import ThreadPoolExecutor, TimeoutError

from workflows.recommendation import graph


SEARCH_POOL = ThreadPoolExecutor(max_workers=4)
SEARCH_TIMEOUT_SECONDS = 45


def make_response(queries: list[str]) -> dict:
    task = SEARCH_POOL.submit(graph.invoke, {"queries": queries})
    try:
        return task.result(timeout=SEARCH_TIMEOUT_SECONDS)
    except TimeoutError:
        task.cancel()
        return {"passed": False, "response": "검색 시간이 초과됐어요. 잠시 후 다시 시도해 주세요.",
                "nodes": ["검색 시간 초과"], "tools": []}
