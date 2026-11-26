from abc import ABC, abstractmethod


class MemoryAdapter(ABC):
    @abstractmethod
    def ingest(self, events): ...

    @abstractmethod
    def retrieve(self, query, limit=10): ...

    @abstractmethod
    def dump_memories(self): ...

    def fork_frozen(self):
        """Override for remote backends with an isolated server-side snapshot."""
        raise NotImplementedError('adapter must provide an isolated frozen query view')

    def retrieve_with_sources(self, query):
        """Text-only integrations explicitly report unavailable source attribution."""
        return {'text':self.retrieve(query), 'sources':None}
