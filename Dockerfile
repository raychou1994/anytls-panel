FROM python:3.12-slim-bookworm
COPY sagernet.asc /etc/apt/keyrings/sagernet.asc
RUN chmod 644 /etc/apt/keyrings/sagernet.asc && printf '%s\n' 'Types: deb' 'URIs: https://packages.sagernet.org/deb/' 'Suites: *' 'Components: *' 'Signed-By: /etc/apt/keyrings/sagernet.asc' >/etc/apt/sources.list.d/sagernet.sources && apt-get update && apt-get install -y --no-install-recommends sing-box openssl util-linux ca-certificates && rm -rf /var/lib/apt/lists/* && sing-box version
RUN pip install --no-cache-dir Flask==3.1.3 waitress==3.0.2 'qrcode[pil]==8.3.1' certbot==5.12.1 && groupadd -g 19787 nodepanel && useradd -M -u 19787 -g 19787 -d /tmp nodepanel
WORKDIR /app
COPY app.py ui.js ui.css index.html ./
RUN chmod 644 /app/* && python -m py_compile app.py
ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["setpriv","--reuid=19787","--regid=19787","--clear-groups","--inh-caps=+net_bind_service","--ambient-caps=+net_bind_service","python","app.py"]
