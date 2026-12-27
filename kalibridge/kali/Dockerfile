FROM kalilinux/kali-rolling

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8

# Everything KaliBridge itself needs, plus the tools any Linux box is expected to have.
RUN apt-get update && apt-get install -y --no-install-recommends \
        bash bash-completion bind9-dnsutils build-essential ca-certificates curl file git gnupg \
        htop iproute2 iputils-ping jq less lsof man-db nano net-tools netcat-traditional \
        openssh-client openvpn p7zip-full procps psmisc python3 python3-psutil python3-yaml \
        ripgrep rsync socat strace sudo tcpdump tmux traceroute tree unzip vim-tiny wget \
        whois wireguard-tools xz-utils zip zsh \
    && rm -rf /var/lib/apt/lists/*

# Python lives on its own volume with its own interpreter, so neither an image rebuild nor
# an `apt full-upgrade` that moves Kali's python3 can break installed packages.
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/
ENV UV_PYTHON_INSTALL_DIR=/opt/python/cpython \
    UV_LINK_MODE=copy \
    VIRTUAL_ENV=/opt/python/venv \
    MPLBACKEND=Agg \
    PAGER=cat \
    GIT_PAGER=cat \
    PATH=/opt/python/venv/bin:/root/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
COPY requirements.txt /opt/kalibridge/requirements.txt
RUN uv venv --python 3.13 --managed-python --seed "$VIRTUAL_ENV" \
    && uv pip install --no-cache -r /opt/kalibridge/requirements.txt

# The security toolset. kali-linux-headless is what a default Kali install carries, minus
# the desktop. Set KALI_METAPACKAGE= (empty) in .env for a small image.
ARG KALI_METAPACKAGE=kali-linux-headless
RUN if [ -n "$KALI_METAPACKAGE" ]; then \
        apt-get update && apt-get install -y $KALI_METAPACKAGE && rm -rf /var/lib/apt/lists/*; \
    fi

COPY agent.py shell.sh entrypoint.sh /opt/kalibridge/
COPY zshrc /opt/kalibridge/zsh/.zshrc
COPY 99kalibridge /etc/apt/apt.conf.d/99kalibridge
RUN chmod 755 /opt/kalibridge/entrypoint.sh \
    && printf '\n[ -r /opt/kalibridge/env.sh ] && . /opt/kalibridge/env.sh\n' >> /etc/profile \
    && printf 'export PATH="%s"\nexport VIRTUAL_ENV="%s"\n' "$PATH" "$VIRTUAL_ENV" > /opt/kalibridge/env.sh

WORKDIR /workspace
HEALTHCHECK --interval=10s --timeout=5s --start-period=60s --start-interval=1s --retries=3 \
    CMD test -e /run/kalibridge/ready && /usr/bin/python3 -I /opt/kalibridge/agent.py --ping
ENTRYPOINT ["/opt/kalibridge/entrypoint.sh"]
