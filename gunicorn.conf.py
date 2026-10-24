import multiprocessing, os
bind = f"0.0.0.0:{os.getenv('PORT', '8000')}"
workers = int(os.getenv("WEB_CONCURRENCY", max(2, multiprocessing.cpu_count())))
threads = 4
timeout = 60
accesslog = "-"
errorlog = "-"
preload_app = False        # each worker opens its own DB connections (safe with SQLAlchemy pools)
