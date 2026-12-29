"""Company property index. Not part of this catalog.

The client lives outside the student tree. Calling it from here refuses.
"""


class OpenSearchMCP:
    def __init__(self, *args, **kwargs):
        raise RuntimeError(
            "OpenSearch is a DataSift company index and is not part of this catalog."
        )
