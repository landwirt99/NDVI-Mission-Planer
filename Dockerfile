FROM python:3.12-slim

WORKDIR /app

# Abhängigkeiten: numpy + Pillow nur für das DGM1-Raster von M-V (ohne beides: Rückfall auf EUDEM)
RUN pip install --no-cache-dir numpy pillow

COPY mission_planner.py .
COPY gui.py .
COPY static/ ./static/

# Ausgabeverzeichnis
RUN mkdir -p /app/output

# Port
EXPOSE 8742

# Datenpfad als Volume
VOLUME ["/app/output"]

ENV DOCKER_CONTAINER=1

CMD ["python3", "gui.py"]
