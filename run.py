import argparse
import json
from pathlib import Path

from forge.audit import audit
from forge.agent import DenialTriageAgent
from forge.catalogue import load_agent
from forge.gateway import Gateway
from forge.phi import Vault


def run_batch(input_dir="documents", agent_name="denial_triage", outbox="outbox",
              vault_path="vault.db", mock=None):
    agent_config = load_agent(agent_name)
    gateway = Gateway(agent_config, mock=mock)
    vault = Vault(vault_path)
    results = []

    for path in sorted(Path(input_dir).glob("*.txt")):
        cid = f"{path.stem}-{__import__('uuid').uuid4().hex[:8]}"
        audit(cid, "letter_received", document_id=path.stem)
        agent = DenialTriageAgent(agent_config, cid, vault, gateway=gateway, outbox=outbox)
        result = agent.run(path.read_text(encoding="utf-8"))
        result["document_id"] = path.stem
        audit(cid, "letter_completed", category=result["category"], action=result["action"],
              human_review=result["human_review"])
        results.append(result)

    return results


def main():
    parser = argparse.ArgumentParser(description="Run Mini-Forge denial triage unattended.")
    parser.add_argument("--input", default="documents", help="Directory of denial letters")
    parser.add_argument("--agent", default="denial_triage", help="Catalogue agent name")
    parser.add_argument("--outbox", default="outbox", help="Action output directory")
    parser.add_argument("--vault", default="vault.db", help="SQLite PHI vault")
    parser.add_argument("--mock", action="store_true", help="Use deterministic mock LLM")
    args = parser.parse_args()

    results = run_batch(args.input, args.agent, args.outbox, args.vault,
                        mock=True if args.mock else None)

    summary_path = Path("logs") / "batch_results.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
