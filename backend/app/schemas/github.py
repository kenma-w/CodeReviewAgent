"""Only the GitHub fields needed by the MVP; unknown upstream fields are ignored."""

from pydantic import BaseModel, Field


class GitHubAccount(BaseModel):
    id: int = Field(gt=0)
    login: str
    type: str = "User"


class GitHubInstallation(BaseModel):
    id: int = Field(gt=0)
    account: GitHubAccount
    suspended_at: str | None = None


class GitHubRepository(BaseModel):
    id: int = Field(gt=0)
    name: str
    owner: GitHubAccount
    private: bool


class GitHubRef(BaseModel):
    sha: str = Field(pattern=r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")


class GitHubPullRequest(BaseModel):
    number: int = Field(gt=0)
    title: str
    body: str | None = None
    state: str
    draft: bool = False
    head: GitHubRef
    base: GitHubRef
    user: GitHubAccount
    changed_files: int = Field(default=0, ge=0)


class GitHubFile(BaseModel):
    filename: str
    previous_filename: str | None = None
    status: str
    additions: int = Field(ge=0)
    deletions: int = Field(ge=0)
    patch: str | None = None


class OAuthToken(BaseModel):
    access_token: str = Field(min_length=1, repr=False)
    expires_in: int = Field(default=28800, gt=0)
