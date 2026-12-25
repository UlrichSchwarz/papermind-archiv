# A minimal stand-in for the Debian 13 LXC of the README.
FROM debian:13
RUN apt-get update && apt-get install -y --no-install-recommends systemd systemd-sysv dbus python3 && rm -rf /var/lib/apt/lists/*
CMD ["/sbin/init"]
