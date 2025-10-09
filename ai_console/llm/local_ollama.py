import requests, os, json

OLLAMA_URL = os.getenv("OLLAMA_URL","http://127.0.0.1:11434/api/chat")
MODEL = os.getenv("OLLAMA_MODEL","llama3:8b-instruct-q5_K_M")

def build_plan_llm(user_text: str) -> dict:
    payload = {
      "model": MODEL,
      "messages": [
        {"role":"system","content":"Zwracaj wyłącznie JSON planu akcji."},
        {"role":"user","content":user_text}
      ],
      "stream": False,
      "options": {"temperature": 0.2}
    }
    try:
        r = requests.post(OLLAMA_URL, json=payload, timeout=30)
        r.raise_for_status()
        out = r.json()["message"]["content"].strip()
        if not out.startswith("{"):
            start = out.find("{"); end = out.rfind("}")
            out = out[start:end+1]
        return json.loads(out)
    except Exception:
        return {"intent":"qa","summary":"Brak akcji – fallback","steps":[]}
