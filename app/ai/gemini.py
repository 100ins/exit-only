import json
from urllib.request import HTTPRedirectHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def extract_game(envelope, report):
    if not isinstance(envelope, dict):
        raise ValueError("Unexpected API response type")
    report["model_version"] = envelope.get("modelVersion")
    report["usage"] = envelope.get("usageMetadata", {})
    candidates = envelope.get("candidates")
    if not isinstance(candidates, list) or len(candidates) != 1:
        raise ValueError("Expected exactly one candidate")
    candidate = candidates[0]
    report["finish_reason"] = candidate.get("finishReason")
    if report["finish_reason"] != "STOP":
        raise ValueError("Candidate did not finish normally")
    parts = candidate.get("content", {}).get("parts", [])
    answer = "".join(part.get("text", "") for part in parts if not part.get("thought"))

    def unique_fields(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError("생성 JSON에 중복 필드가 있습니다.")
        return fields

    return json.loads(answer, object_pairs_hook=unique_fields)
