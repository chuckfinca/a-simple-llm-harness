FROM python:3.12-slim

# duckdb lets atelier's region/orientation/ask agents query the
# DuckDB-over-Arrow ir.duckdb projection (ATELIER_LLM_QUERY_ENGINE=duckdb).
# The sandbox runs with --network=none, so it must be baked in — the
# agent can't pip-install at runtime. sqlite3 is stdlib (default engine).
# pillow, opencv (headless), scikit-image and matplotlib let agents
# analyse and edit images (page photos, renders) and draw on them;
# show() (show.py) sends the results back to the model as images.
RUN pip install --no-cache-dir numpy pandas scipy duckdb pillow \
    opencv-python-headless scikit-image matplotlib

COPY show.py /usr/local/lib/python3.12/site-packages/show.py

# The filesystem is read-only apart from /tmp: matplotlib needs a
# writable config directory, and no display.
ENV MPLBACKEND=Agg MPLCONFIGDIR=/tmp/matplotlib

RUN useradd --create-home --shell /bin/false sandbox
USER sandbox
WORKDIR /home/sandbox
