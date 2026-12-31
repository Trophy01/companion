"""Send small coding jobs to Cody's Qwen model. Usage: cody.py jobs.json outdir"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

PROFILE = os.path.expanduser("~/.hermes/profiles/cody/")
MAX_REPLY = 2048  # the server rejects 3072


def server():
    """Return (chat URL, API key) from Cody's own Hermes profile."""
    cfg = open(PROFILE + "config.yaml").read()
    base, name = re.search(r"base_url:\s*(\S+)\n\s+key_env:\s*(\S+)", cfg).groups()
    url = base.rstrip("/") + "/chat/completions"
    for path in (PROFILE + ".env", os.path.expanduser("~/.hermes/.env")):
        for line in open(path):
            if line.startswith(name + "="):
                return url, line.split("=", 1)[1].strip().strip("\"'")
    raise SystemExit("no API key for Cody's server")


def ask(srv, messages):
    url, key = srv
    body = {"model": "qwen3.6-35b-a3b", "stream": True, "max_tokens": MAX_REPLY,
            "temperature": 0.2, "messages": messages}
    req = urllib.request.Request(url, json.dumps(body).encode(), {
        "Authorization": "Bearer " + key, "Content-Type": "application/json"})
    text, finish = "", None
    with urllib.request.urlopen(req, timeout=300) as res:
        for line in res:
            if not line.startswith(b"data: {"):
                continue
            msg = json.loads(line[6:])
            if msg.get("error"):
                raise RuntimeError(msg["error"])
            for c in msg.get("choices", []):
                text += c["delta"].get("content") or ""
                finish = c.get("finish_reason") or finish
    return text, finish


def job(key, system, prompt):
    base = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    text, finish = ask(key, base)
    for _ in range(2):
        if finish != "length":
            break
        more, finish = ask(key, base + [
            {"role": "assistant", "content": text},
            {"role": "user", "content": "Continue exactly where you stopped. No repetition, no fence."}])
        text += more
    text = re.sub(r"^\s*```\w*\n", "", text)
    return re.sub(r"\n```\s*$", "\n", text), finish


def main():
    jobs, out = json.load(open(sys.argv[1])), sys.argv[2]
    os.makedirs(out, exist_ok=True)
    key = server()
    for name, prompt in jobs["files"].items():
        # Finished jobs are recorded so an interrupted queue can simply be rerun.
        done = os.path.join(".cody", os.path.basename(sys.argv[1]) + "." + name + ".done")
        if os.path.exists(done):
            print(name, "already done", flush=True)
            continue
        start = time.time()
        if isinstance(prompt, dict):  # fix job: current file plus review notes
            code = open(prompt["edit"]).read()
            prompt = (f"Fix this file and return the complete corrected file.\nReview notes:\n"
                      f"{prompt['notes']}\n\nCurrent {name}:\n{code}")
        try:
            text, finish = job(key, jobs["system"], prompt)
            open(os.path.join(out, name), "w").write(text)
            if finish == "stop":
                os.makedirs(".cody", exist_ok=True)
                open(done, "w").close()
            print(name, finish, len(text.splitlines()), "lines", f"{time.time()-start:.0f}s", flush=True)
        except urllib.error.HTTPError as e:
            print(name, "FAILED", e.code, e.read().decode()[:200], flush=True)
        except Exception as e:
            print(name, "FAILED", repr(e), flush=True)


main()
