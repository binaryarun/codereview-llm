import subprocess
import sys

if __name__ == "__main__":
    subprocess.run(
        [
            sys.executable, "-m", "celery",
            "-A", "workers.celery_app",
            "worker",
            "--concurrency=3",
            "--loglevel=info",
        ]
    )