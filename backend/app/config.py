"""Configuration using pydantic-settings.
Loads values from the root .env file.
"""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    # Network configuration
    fuji_rpc_url: str = "https://api.avax-test.network/ext/bc/C/rpc"
    chain_id: int = 43113
    explorer_base_url: str = "https://testnet.snowscan.xyz"
    cors_origins: str = "http://localhost:5173,http://localhost:3000"
    # Private keys – optional; only loaded if present (DEPLOYER_PRIVATE_KEY is optional)
    deployer_private_key: str | None = None
    bank_a_private_key: str | None = None
    bank_b_private_key: str | None = None

    # Contract deployment info – env var takes precedence, else loaded from deployments/fuji.json
    contract_address: str | None = None
    contract_abi: list | None = None

    model_config = SettingsConfigDict(
        env_file=str(Path(__file__).resolve().parents[2] / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    def load_contract_data(self) -> None:
        """Load contract address (if not set via env) and ABI relative to repo root."""
        import json

        repo_root = Path(__file__).resolve().parents[2]
        # Load address from deployments/fuji.json only if CONTRACT_ADDRESS env var not set
        if not self.contract_address:
            manifest_path = repo_root / "deployments" / "fuji.json"
            if manifest_path.is_file():
                with manifest_path.open() as f:
                    data = json.load(f)
                    self.contract_address = data.get("contractAddress") or data.get("address")
        # Load ABI
        abi_path = repo_root / "shared" / "InvoiceRegistry.abi.json"
        if abi_path.is_file():
            with abi_path.open() as f:
                self.contract_abi = json.load(f)

# Create a singleton Settings instance that can be imported elsewhere
settings = Settings()
settings.load_contract_data()
