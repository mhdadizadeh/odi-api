# Security

Report vulnerabilities privately to the maintainer through GitHub's private vulnerability reporting when available. Include the version, the affected interface and a reproducible example built from synthetic metadata.

Use a dedicated database account with SELECT on the required repository metadata. The web service and MCP tools return configuration and expressions from the repository. Grant application access only to people who may inspect that metadata.

Run the service behind HTTPS for network access. Set the application cookie to Secure with `ODI_COOKIE_SECURE=1` when using HTTPS. The API does not require an external model provider. Store MCP bearer tokens as secrets and keep raw metadata inside the deployment's approved boundary.
