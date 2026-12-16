"""Embeddings computed on this machine with fastembed (ONNX, CPU): free, offline after the first model download."""
from search.vector_store import EMBED_MODEL


class LocalEmbedder:
    def __init__(self, model_name=EMBED_MODEL):
        from fastembed import TextEmbedding
        self._model = TextEmbedding(model_name)

    def embed_documents(self, texts, batch_size=64):
        return [[float(x) for x in v] for v in self._model.embed(list(texts), batch_size=batch_size)]

    def embed_query(self, text):
        """BGE models are trained to read a search query differently from a document: use the query path."""
        return [float(x) for x in next(iter(self._model.query_embed([text])))]
