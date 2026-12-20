FROM python:3.13-alpine
ENV PYTHONDONTWRITEBYTECODE=1
COPY --chmod=644 bot.py /app/bot.py
RUN mkdir /data && chown 1000:1000 /data
USER 1000:1000
VOLUME /data
CMD ["python", "/app/bot.py"]
