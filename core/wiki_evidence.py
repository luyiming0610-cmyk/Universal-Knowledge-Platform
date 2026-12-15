"""Request-local evidence lookup. Never cache evidence across requests."""
from collections import defaultdict

BATCH_SIZE = 256


def batches(values):
    values = list(dict.fromkeys(values))
    for offset in range(0, len(values), BATCH_SIZE):
        yield values[offset:offset + BATCH_SIZE]


class EvidenceLookup:
    def __init__(self, collection, knowledge_base, filters):
        self.collection = collection
        self.kb = knowledge_base
        self.filters = dict(filters or {})
        self.by_id = {}
        self.by_source = {}

    @classmethod
    def open(cls, kb, filters):
        import chromadb
        from config import VECTOR_DB_DIR
        from core.vector_store import collection_name_for

        client = chromadb.PersistentClient(path=str(VECTOR_DB_DIR))
        try:
            collection = client.get_collection(collection_name_for(kb))
        except chromadb.errors.NotFoundError:
            collection = None
        return cls(collection, kb, filters)

    @staticmethod
    def rows(records):
        return zip(records.get('ids') or [], records.get('documents') or [],
                   records.get('metadatas') or [])

    def valid(self, row, source, evidence):
        if row is None or not evidence:
            return False
        identifier, text, meta = row
        return bool(text and meta and meta.get('chunk_id') == identifier
                    and meta.get('knowledge_base') == self.kb
                    and meta.get('source') == source and evidence in text
                    and all(meta.get(key) == value for key, value in self.filters.items()))

    def load_ids(self, identifiers):
        if self.collection is None:
            return
        for batch in batches(i for i in identifiers if i and i not in self.by_id):
            self.by_id.update(dict.fromkeys(batch))
            records = self.collection.get(ids=batch, include=['documents', 'metadatas'])
            for row in self.rows(records):
                if row[0] in batch:
                    self.by_id[row[0]] = row

    def load_sources(self, sources):
        if self.collection is None:
            return
        for batch in batches(s for s in sources if s and s not in self.by_source):
            self.by_source.update({source: [] for source in batch})
            records = self.collection.get(
                where={'source': {'$in': batch}}, include=['documents', 'metadatas'])
            grouped = defaultdict(list)
            for row in self.rows(records):
                source = (row[2] or {}).get('source')
                if source in batch:
                    grouped[source].append(row)
            for source, rows in grouped.items():
                # Stable choice if the same evidence occurs in multiple chunks.
                self.by_source[source] = sorted(rows, key=lambda row: row[0])

    def match(self, source, evidence, chunk_id=None):
        if chunk_id is not None:
            row = self.by_id.get(chunk_id)
            return row if self.valid(row, source, evidence) else None
        return next((row for row in self.by_source.get(source, [])
                     if self.valid(row, source, evidence)), None)
