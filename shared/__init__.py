# Every process imports this package first or early on, so none can log a secret.
from shared.logs import keep_secrets_out

keep_secrets_out()
