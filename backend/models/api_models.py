from pydantic import BaseModel, Field


class RepositoryQuestion(BaseModel):
    question: str = Field(min_length=3, max_length=4000)
    top_k: int = Field(default=5, ge=1, le=15)


class RepositoryUploadResponse(BaseModel):
    repository_id: str
    file_count: int
    message: str


class RepositoryIndexResponse(BaseModel):
    repository_id: str
    chunks_indexed: int
    symbols_indexed: int
    relationships_indexed: int
    internal_calls: int
    external_or_unresolved_calls: int
    message: str



class GitHubRepositoryImport(BaseModel):
    repository_url: str = Field(min_length=15, max_length=500)



class CodeChangeRequest(BaseModel):
    request: str = Field(min_length=3, max_length=4000)
    top_k: int = Field(default=8, ge=1, le=15)


class CodeProposalRequest(BaseModel):
    request: str = Field(min_length=3, max_length=4000)
    plan: dict


class CodeApplyRequest(BaseModel):
    proposal_id: str = Field(min_length=1, max_length=100)
    approved: bool = False


class RepositoryExecutionRequest(BaseModel):
    action: str = Field(pattern="^(run_file|pytest)$")
    target: str = Field(default="", max_length=500)
    timeout: int = Field(default=30, ge=1, le=60)
