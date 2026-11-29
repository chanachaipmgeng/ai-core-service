"""BFF job queue. One implementation is selected by JOB_QUEUE_BACKEND.

In-process jobs are Postgres rows when OPS_STORE_BACKEND=postgres. Redis is the
only external broker.
"""
