from workflows.recommendation import graph


def make_response(queries: list[str]) -> dict:
    return graph.invoke({"queries": queries})
