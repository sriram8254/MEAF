# MEAF Apply & Build runner image.
#
# Contains only Python (for the runner script) and Apache Maven. It deliberately ships NO JDK:
# the runner downloads each JDK the job needs (Eclipse Temurin, SHA-256 verified) into the
# persistent cache volume mounted at /cache, and reuses it for later jobs.
#
# Build (the backend also builds it automatically on the first Apply if it is missing):
#   docker build -t meaf-runner:local backend/docker/runner
FROM python:3.12-slim-bookworm

ARG MAVEN_VERSION=3.9.11
ARG MAVEN_BASE_URL=https://archive.apache.org/dist/maven/maven-3

# Download Maven and verify it against the SHA-512 published next to it.
RUN python3 -c "import hashlib, os, tarfile, urllib.request as u; \
url = os.environ['MAVEN_BASE_URL'] + '/' + os.environ['MAVEN_VERSION'] + '/binaries/apache-maven-' + os.environ['MAVEN_VERSION'] + '-bin.tar.gz'; \
data = u.urlopen(url, timeout=300).read(); \
expected = u.urlopen(url + '.sha512', timeout=60).read().decode().split()[0].strip().lower(); \
actual = hashlib.sha512(data).hexdigest(); \
assert actual == expected, 'Maven checksum mismatch'; \
open('/tmp/maven.tar.gz', 'wb').write(data); \
tarfile.open('/tmp/maven.tar.gz').extractall('/opt', filter='tar')"
RUN mv /opt/apache-maven-${MAVEN_VERSION} /opt/maven \
 && ln -s /opt/maven/bin/mvn /usr/local/bin/mvn \
 && rm -f /tmp/maven.tar.gz \
 && mkdir -p /cache /job /opt/meaf \
 && chmod 1777 /cache /job

COPY meaf_runner.py /opt/meaf/meaf_runner.py

# The backend runs the container as the calling user on Linux/macOS, so HOME must be writable.
ENV HOME=/tmp \
    PYTHONUNBUFFERED=1 \
    MAVEN_OPTS="-Xmx2g"

LABEL org.opencontainers.image.title="meaf-runner" \
      org.opencontainers.image.description="MEAF Apply & Build runner: OpenRewrite + Maven with on-demand JDKs"

WORKDIR /job
ENTRYPOINT ["python3", "/opt/meaf/meaf_runner.py"]
CMD ["/job/job.json"]
