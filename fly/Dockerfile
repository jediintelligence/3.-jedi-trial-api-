# One-shot Betfair reachability check. No credentials in the image.
FROM python:3.12-slim
WORKDIR /app
COPY *.py ./
CMD ["python3", "-u", "probe.py"]
