FROM fedora:45

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TRANSCODE_HW_ACCEL=none

WORKDIR /app

# Install Python, PostgreSQL headers, curl for healthchecks, and RPM Fusion free repo
# then swap ffmpeg-free for full ffmpeg so common codecs/containers work in testing.
RUN dnf -y --refresh upgrade \
    && dnf -y install --setopt=install_weak_deps=False \
       python3 python3-pip gcc libpq-devel curl \
       https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-45.noarch.rpm \
    && dnf -y --refresh swap --allowerasing ffmpeg-free ffmpeg \
    && dnf clean all

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Run as a normal user ("app"), not root. ffprobe/FFmpeg read downloaded media
# files, the most exposed input this server has; if a bad file ever exploited
# a bug in them, the attacker would get only this user's limited rights.
# (Found by a Greptile security review; keep it.)
# The transcode cache folder is created here, owned by "app", so the Docker
# volume mounted on it starts out writable for that user.
# The user is created with the fixed UID 1000 (instead of the previous 10001),
# and ownership of /app and the cache folder is given to UID/GID 1000 using
# numeric IDs, so it does not depend on name lookups. This is done in a single
# RUN step to keep the image layers small.
RUN useradd --system --uid 1000 --home-dir /app --shell /sbin/nologin app \
    && mkdir -p /tmp/transcode-cache \
    && chown -R 1000:1000 /app /tmp/transcode-cache

COPY . .

# Drop root privileges: everything after this line, including the running
# server (CMD), executes as UID 1000 ("app"). Using the numeric UID lets
# container runtimes verify the container is non-root. Keep this USER
# instruction as the last one, right before CMD.
USER 1000

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
