# Headless sway for tests/clipboard: a Wayland compositor with a seat, wl-clipboard
# as "another application" and wtype for keyboard focus and real key events.
FROM ubuntu:24.04
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
       sway wl-clipboard wtype libgl1-mesa-dri libegl1 \
    && rm -rf /var/lib/apt/lists/*
COPY sway.conf /sway.conf
