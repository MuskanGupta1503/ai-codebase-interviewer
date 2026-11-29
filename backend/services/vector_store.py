from backend.config import CHROMA_DB_PATH

import chromadb

DB_PATH = str(CHROMA_DB_PATH)

client = chromadb.PersistentClient(path=DB_PATH)


def get_collection(repository_id: str):
    collection_name = f"repo_{repository_id.replace('-', '_')}"

    return client.get_or_create_collection(
        name=collection_name,
        metadata={"hnsw:space": "cosine"}
    )


def store_chunks(repository_id: str, chunks: list, embedding_model):
    collection = get_collection(repository_id)

    # Remove old records before re-indexing
    if collection.count() > 0:
        collection.delete(
            where={"repository_id": repository_id}
        )

    documents = []
    embeddings = []
    ids = []
    metadatas = []

    for index, chunk in enumerate(chunks):

        chunk_type = chunk.get("type", "code")
        chunk_name = chunk.get("name", "unknown")

        document = (
            f"File: {chunk['file']}\n"
            f"Code type: {chunk_type}\n"
            f"Name: {chunk_name}\n"
            f"Code:\n{chunk['content']}"
        )

        vector = embedding_model.encode(document).tolist()

        documents.append(document)
        embeddings.append(vector)
        ids.append(f"{repository_id}_{index}")

        metadatas.append({
            "repository_id": repository_id,
            "file": chunk["file"],
            "start_line": chunk["start_line"],
            "end_line": chunk["end_line"],
            "type": chunk_type,
            "name": chunk_name
        })

    if documents:
        collection.add(
            ids=ids,
            documents=documents,
            embeddings=embeddings,
            metadatas=metadatas
        )

    return collection.count()



def search_similar_code(
    repository_id: str,
    question: str,
    embedding_model,
    top_k: int = 5,
    max_distance: float = 0.8
):
    collection = get_collection(repository_id)

    if collection.count() == 0:
        return []

    query_embedding = embedding_model.encode(question).tolist()

    results = collection.query(
        query_embeddings=[query_embedding],
        n_results=min(top_k, collection.count())
    )

    matches = []

    for i in range(len(results["ids"][0])):
        metadata = results["metadatas"][0][i]
        distance = results["distances"][0][i]

        if distance > max_distance:
            continue

        matches.append({
            "file": metadata["file"],
            "start_line": metadata["start_line"],
            "end_line": metadata["end_line"],
            "type": metadata["type"],
            "name": metadata["name"],
            "content": results["documents"][0][i],
            "distance": distance
        })

    return matches


def clear_repository_chunks(repository_id: str):
    """Remove all semantic records belonging to a repository."""
    collection = get_collection(repository_id)

    if collection.count() > 0:
        collection.delete(where={"repository_id": repository_id})
