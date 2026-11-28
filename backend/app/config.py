"""Configuration using pydantic-settings.
Loads values from the root .env file.
"""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    # Network configuration
    fuji_rpc_url: str = "https://api.avax-test.network/ext/bc/C/rpc"
    explorer_base_url: str = "https://testnet.snowscan.xyz"
    cors_origins: str = "http://localhost:5173,http://localhost:3000"
    # Private keys – optional; only loaded if present
    deployer_private_key: str | None = None
    bank_a_private_key: str | None = None
    bank_b_private_key: str | None = None

    # Contract deployment info – loaded at runtime
    contract_address: str | None = None
    contract_abi: list | None = None

    model_config = SettingsConfigDict(env_file=str(Path(__file__).resolve().parents[2] / ".env"), env_file_encoding="utf-8")

    def load_contract_data(self) -> None:
        """Load contract address and ABI from deployment manifest and ABI file.
        This method can be called after the Settings instance is created.
        """
        import json
        from pathlib import Path

        # Load address from deployments/fuji.json
        manifest_path = Path(__file__).resolve().parents[2] / "deployments" / "fuji.json"
        if manifest_path.is_file():
            with manifest_path.open() as f:
                data = json.load(f)
                # The manifest may contain a mapping of contract names to addresses
                # We look for the key that matches the contract name used in the project.
                # The ABI file name gives the contract name.
                self.contract_address = data.get("contractAddress") or data.get("address")
        # Load ABI
        abi_path = Path(__file__).resolve().parents[2] / "shared" / "InvoiceRegistry.abi.json"
        if abi_path.is_file():
            with abi_path.open() as f:
                self.contract_abi = json.load(f)

# Create a singleton Settings instance that can be imported elsewhere
settings = Settings()
settings.load_contract_data()
