import sys, os, threading, time
sys.path.insert(0, r"D:\量化\dzhjiuyang")
os.chdir(r"D:\量化\dzhjiuyang")

from dzhjiuyang.board_ui import serve_board_ui
from dzhjiuyang.datasource import OfflineDzhDataSource

def run():
    try:
        ds = OfflineDzhDataSource(r"D:\dzh2")
        serve_board_ui(
            dzh_root=r"D:\dzh2",
            data_source=ds,
            host="127.0.0.1",
            port=8899,
            limit=5,
            open_browser=False,
        )
    except Exception as e:
        print(f"ERROR: {e}", flush=True)

t = threading.Thread(target=run, daemon=True)
t.start()
time.sleep(8)  # Wait for server to start
print("Server should be at http://127.0.0.1:8899/")
print("Press Ctrl+C or close this window to stop")
try:
    while t.is_alive():
        time.sleep(1)
except KeyboardInterrupt:
    print("Stopping...")