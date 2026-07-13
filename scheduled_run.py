import subprocess
import time
from pathlib import Path

# List your scripts in execution order
SCRIPTS = [
    "/home/user/project/script1.py",
    "/home/user/project/script2.py",
    "/home/user/project/script3.py",
    "/home/user/project/script4.py",
    "/home/user/project/script5.py",
    "/home/user/project/script6.py",
]

PYTHON = "/usr/bin/python3"

LOG_DIR = Path("/home/user/project/logs")
LOG_DIR.mkdir(exist_ok=True)

GAP_SECONDS = 120  # 2 minutes


def launch(script_path):
    script_name = Path(script_path).stem
    log_file = LOG_DIR / f"{script_name}.log"

    with open(log_file, "wb") as log:
        subprocess.Popen(
            [PYTHON, script_path],
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True
        )

    print(f"Launched {script_name}")


def main():
    for script in SCRIPTS:
        launch(script)
        time.sleep(GAP_SECONDS)


if __name__ == "__main__":
    main()