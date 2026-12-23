FROM python:3.13-alpine
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY --chmod=755 greenlightarr greenlightarr
RUN mkdir /data && chown 1000:1000 /data
USER 1000:1000
VOLUME /data
CMD ["python", "-m", "greenlightarr"]
