import subprocess, sys, time, os
os.chdir(r"D:\量化\dzhjiuyang")

proc = subprocess.Popen(
    [sys.executable, "-u", "-m", "dzhjiuyang", "board-ui-server",
     "--dzh-root", r"D:\dzh2", "--data-source", "dzh",
     "--host", "127.0.0.1", "--port", "8899", "--limit", "5"],
    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    text=True, bufsize=1
)

start = time.time()
lines = []
while time.time() - start < 30:
    line = proc.stdout.readline()
    if line:
        print(line, end="")
        lines.append(line)
        if "已启动" in line or "http" in line:
            break
    elif proc.poll() is not None:
        break
    time.sleep(0.5)

if proc.poll() is None:
    print("\nServer running at http://127.0.0.1:8899/")
    print(f"PID: {proc.pid}")
else:
    print(f"\nServer exited with code {proc.returncode}")
    # Read remaining output
    remaining = proc.stdout.read()
    if remaining:
        print(remaining)