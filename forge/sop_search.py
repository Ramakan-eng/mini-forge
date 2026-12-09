import re
from pathlib import Path


class SOPSearch:
    def __init__(self, directory="sops"):
        self.directory = Path(directory)

    def search(self, query, limit=3):
        query_terms = [term.lower() for term in re.findall(r"[a-z0-9]+", query)]
        results = []

        for path in sorted(self.directory.glob("*.md")):
            text = path.read_text(encoding="utf-8")
            front_matter = text.split("---", 2)
            if len(front_matter) < 3:
                continue
            if not re.search(r"(?m)^status:\s*approved\s*$", front_matter[1], re.I):
                continue

            sop_id_match = re.search(r"(?i)SOP-\d+", text)
            if not sop_id_match:
                continue
            sop_id = sop_id_match.group(0).upper()

            searchable = re.sub(r"[^a-z0-9]+", " ", text.lower())
            score = sum(searchable.count(term) for term in query_terms)
            results.append((score, sop_id, text))

        results.sort(key=lambda item: item[0], reverse=True)
        return [{"sop_id": sop_id, "text": text}
                for score, sop_id, text in results[:limit] if score > 0]

    def get(self, sop_id):
        for result in self.search(sop_id):
            if result["sop_id"].upper() == sop_id.upper():
                return result
        for path in sorted(self.directory.glob("*.md")):
            text = path.read_text(encoding="utf-8")
            if re.search(r"(?m)^status:\s*approved\s*$", text.split("---", 2)[1] if "---" in text else "", re.I):
                if re.search(rf"(?i)\b{re.escape(sop_id)}\b", text):
                    return {"sop_id": sop_id.upper(), "text": text}
        return None
