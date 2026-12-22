FROM python:3.12-alpine
RUN apk add --no-cache openssl
COPY sink.py send.py /srv/
CMD ["python", "-u", "/srv/sink.py"]
