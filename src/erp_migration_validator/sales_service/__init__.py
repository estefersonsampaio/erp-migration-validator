"""A simulated sales system (the second data source), served as a small web API.

``data.py`` builds its customers and orders from the same generator as the ERP, so the two
systems agree on purpose. ``app.py`` serves them the way a real sales platform would: with a
token, in pages, with a request limit and with an occasional server error.
"""
