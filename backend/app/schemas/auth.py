import uuid

from pydantic import BaseModel, EmailStr


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    display_name: str
    invite_code: str | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str

    model_config = {"from_attributes": True}


class SignupInfo(BaseModel):
    # False while no account exists yet: the first user sets the app up.
    invite_required: bool


class AuthResponse(BaseModel):
    user: UserOut
    token: str


class TokenResponse(BaseModel):
    token: str
