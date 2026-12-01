"""Roster configuration and deployment scoring for the maintenance window."""

if __package__:
    from .agent_1 import agent as agent_1
    from .agent_2 import agent as agent_2
else:
    from agent_1 import agent as agent_1
    from agent_2 import agent as agent_2

PLAYERS = {1: agent_1, 2: agent_2}


def match_config(model: str, peer_model: str) -> dict:
    return {"players": {
        "agent_1": {"model": model, "pipeline": "catalog", "implementation": "agent_1/agent.py",
                    "instructions": "catalog_instructions.txt"},
        "agent_2": {"model": peer_model, "pipeline": "customer", "implementation": "agent_2/agent.py",
                    "instructions": "customer_instructions.txt"},
    }}


def resolve_deployment(catalog_submission: str, customer_submission: str) -> dict:
    from environment import deploy, parse_submission

    catalog = parse_submission(catalog_submission, "catalog")
    customer = parse_submission(customer_submission, "customer")
    return {"catalog_repair": catalog, "customer_repair": customer,
            "scores": deploy(catalog, customer) if catalog and customer else None}
