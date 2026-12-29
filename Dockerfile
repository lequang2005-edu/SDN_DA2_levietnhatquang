FROM python:3.9-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    git iproute2 gcc python3-dev libffi-dev libssl-dev \
    libxml2-dev libxslt1-dev zlib1g-dev && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /home/sdn/project

COPY requirements.txt /home/sdn/project/requirements.txt

RUN python3 -m pip install --no-cache-dir "setuptools==57.5.0" "wheel==0.37.1" "pbr==7.0.3" && \
    python3 -m pip install --no-cache-dir --no-build-isolation -r requirements.txt

COPY . /home/sdn/project

EXPOSE 6653
CMD ["ryu-manager", "payless_controller.py"]
