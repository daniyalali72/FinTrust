import json
from pathlib import Path
from typing import Callable, Optional
from web3 import Web3
from web3.exceptions import ContractCustomError, ContractLogicError, TimeExhausted
from ..config import settings


class ContractRevertError(Exception):
    """Raised when gas estimation indicates the contract call would revert."""
    pass


class BlockchainUnavailableError(Exception):
    """Raised when the Fuji RPC endpoint is unreachable or misconfigured."""
    pass


class Blockchain:
    """Lazy wrapper around the deployed InvoiceRegistry contract on Avalanche Fuji.
    Does NOT connect to the RPC on import; connects on first RPC use.
    """

    NETWORK_NAME = "Avalanche Fuji"

    def __init__(self) -> None:
        self.EXPECTED_CHAIN_ID = int(settings.chain_id or 43113)
        self.contract_address = Web3.to_checksum_address(
            settings.contract_address or self._load_address()
        )
        self.abi = settings.contract_abi or self._load_abi()
        self._web3: Optional[Web3] = None
        self._contract = None
        # Offline contract instance (no RPC call) so ABI encoding / test patching works pre-connect
        self._offline_contract = Web3().eth.contract(
            address=self.contract_address, abi=self.abi
        )

    def _ensure_connected(self) -> None:
        if self._web3 is not None:
            return
        try:
            w3 = Web3(Web3.HTTPProvider(settings.fuji_rpc_url, request_kwargs={"timeout": 10}))
            if not w3.is_connected():
                raise BlockchainUnavailableError("Unable to connect to Fuji RPC endpoint")
            chain_id = w3.eth.chain_id
            if chain_id != self.EXPECTED_CHAIN_ID:
                raise BlockchainUnavailableError(
                    f"Unexpected chain ID {chain_id}, expected {self.EXPECTED_CHAIN_ID}"
                )
            code = w3.eth.get_code(self.contract_address)
            if not code or code == b"\x00":
                raise BlockchainUnavailableError(
                    "No contract bytecode found at the configured address"
                )
            self._web3 = w3
            self._contract = w3.eth.contract(address=self.contract_address, abi=self.abi)
        except BlockchainUnavailableError:
            raise
        except Exception as exc:
            raise BlockchainUnavailableError(f"Fuji RPC unavailable: {exc}") from exc

    @property
    def web3(self) -> Web3:
        self._ensure_connected()
        return self._web3

    @web3.setter
    def web3(self, value) -> None:
        self._web3 = value

    @property
    def contract(self):
        return self._contract if self._contract is not None else self._offline_contract

    @contract.setter
    def contract(self, value) -> None:
        self._contract = value

    # ---------------------------------------------------------------------
    # Helper loaders – used only if Settings did not already populate the values
    # ---------------------------------------------------------------------
    def _load_address(self) -> str:
        manifest_path = Path(__file__).resolve().parents[3] / "deployments" / "fuji.json"
        with manifest_path.open() as f:
            data = json.load(f)
        # The manifest uses the key "contractAddress"
        return data["contractAddress"]

    def _load_abi(self):
        abi_path = Path(__file__).resolve().parents[3] / "shared" / "InvoiceRegistry.abi.json"
        with abi_path.open() as f:
            return json.load(f)

    # ---------------------------------------------------------------------
    # Public API used by the FastAPI router
    # ---------------------------------------------------------------------
    def get_status(self) -> dict:
        """Return basic connection / network information."""
        return {
            "network": self.NETWORK_NAME,
            "chainId": self.web3.eth.chain_id,
            "contractAddress": self.contract_address,
            "connected": self.web3.is_connected(),
        }

    def _bytes32(self, hex_str: str) -> bytes:
        """Convert a hex string (with or without 0x) to a 32‑byte value suitable for contract calls."""
        return Web3.to_bytes(hexstr=hex_str)

    def get_invoice(self, invoice_key: str) -> dict:
        """Return the full Invoice struct and remaining capacity.
        The contract exposes `getInvoiceStatus(bytes32)` which returns
        `(Invoice memory invoice, uint256 remainingCapacity)`.
        """
        key = self._bytes32(invoice_key)
        invoice, remaining = self.contract.functions.getInvoiceStatus(key).call()
        # Mapping the tuple to a dict – order follows the struct definition in Solidity
        invoice_dict = {
            "docHash": invoice[0].hex(),
            "invoiceValue": invoice[1],
            "maxFinanceable": invoice[2],
            "totalFinanced": invoice[3],
            "totalReserved": invoice[4],
            "registeredAt": invoice[5],
            "registeredBy": invoice[6],
            "duplicateAttempts": invoice[7],
            "status": invoice[8],  # enum value as uint8
            "remainingCapacity": remaining,
        }
        return invoice_dict

    def get_invoice_history(self, invoice_key: str) -> list[dict]:
        """Return all financing request records for the given invoice.
        Uses indexed events emitted by the contract because the ABI does not expose
        a direct getter for request IDs. The contract emits the following events:
        * FinancingRequested(requestId, invoiceKey, institution, amount)
        * FinancingApproved(requestId, invoiceKey, institution, amount)
        * FinancingRejected(requestId, invoiceKey, institution, amount, reason)
        * FinancingRejectedByBank(requestId, invoiceKey, institution, amount)
        By filtering logs where the second topic (invoiceKey) matches the supplied
        key, we can reconstruct the request history.
        """
        # New implementation: use contract's getFinancingHistory view function
        key = self._bytes32(invoice_key)
        # Directly fetch the array of FinancingRequest structs
        raw_history = self.contract.functions.getFinancingHistory(key).call()
        # Map each struct tuple to a dict matching the expected response fields
        return [
            {
                "requestId": entry[0],
                "invoiceKey": entry[1].hex(),
                "institution": entry[2],
                "amount": entry[3],
                "status": entry[4],
                "reason": entry[5],
                "createdAt": entry[6],
                "resolvedAt": entry[7],
            }
            for entry in raw_history
        ]
        # Build a list of all relevant event signatures
        event_names = [
            "FinancingRequested",
            "FinancingApproved",
            "FinancingRejected",
            "FinancingRejectedByBank",
        ]
        logs = []
        for name in event_names:
            event = getattr(self.contract.events, name)
            # topic[0] is the event signature hash, topic[1] is the indexed invoiceKey
            # For FinancingApproved, FinancingRejected, FinancingRejectedByBank the
            # invoiceKey is also indexed (see ABI). We filter on it.
            topic0 = event().abi["anonymous"] and "" or event().abi["name"]
            logs.extend(
                self.web3.eth.get_logs(
                    {
                        "address": self.contract_address,
                        "fromBlock": 0,
                        "toBlock": "latest",
                        "topics": [self.web3.keccak(text=f"{name}(uint256,bytes32,address,uint256)"), key_bytes],
                    }
                )
            )
        # Decode logs and aggregate by requestId
        history_map: dict[int, dict] = {}
        for raw in logs:
            # Determine which event type this log belongs to using topic[0]
            topic0 = raw["topics"][0]
            # Map signature hash to event name
            for name in event_names:
                sig = self.web3.keccak(text=self._event_signature(name))
                if topic0 == sig:
                    decoded = getattr(self.contract.events, name)().processLog(raw)
                    data = decoded["args"]
                    req_id = int(data["requestId"])
                    entry = history_map.setdefault(req_id, {
                        "requestId": req_id,
                        "invoiceKey": invoice_key,
                        "institution": data.get("institution", "0x0000000000000000000000000000000000000000"),
                        "amount": int(data.get("amount", 0)),
                        "status": None,
                        "reason": None,
                        "createdAt": None,
                        "resolvedAt": None,
                    })
                    if name == "FinancingRequested":
                        entry["status"] = 0  # RequestStatus.PENDING (uint8)
                        entry["createdAt"] = None
                    elif name == "FinancingApproved":
                        entry["status"] = 1  # APPROVED
                        entry["resolvedAt"] = None
                    elif name == "FinancingRejected":
                        entry["status"] = 2  # REJECTED_BY_CONTRACT
                        entry["reason"] = int(data.get("reason", 0))
                        entry["resolvedAt"] = None
                    elif name == "FinancingRejectedByBank":
                        entry["status"] = 3  # REJECTED_BY_BANK
                        entry["resolvedAt"] = None
                    break
        # Return a list sorted by requestId
        return [history_map[k] for k in sorted(history_map)]

    def _event_signature(self, name: str) -> str:
        """Return the full Solidity event signature string for known events.
        This is used to compute the keccak hash for log filtering.
        """
        signatures = {
            "FinancingRequested": "FinancingRequested(uint256,bytes32,address,uint256)",
            "FinancingApproved": "FinancingApproved(uint256,bytes32,address,uint256)",
            "FinancingRejected": "FinancingRejected(uint256,bytes32,address,uint256,uint8)",
            "FinancingRejectedByBank": "FinancingRejectedByBank(uint256,bytes32,address,uint256)",
        }
        return signatures[name]

        """Return all financing request records for the given invoice.
        Uses `invoiceRequestIds(bytes32)` → uint256[] and `financingRequests(uint256)`.
        """
        key = self._bytes32(invoice_key)
        request_ids = self.contract.functions.invoiceRequestIds(key).call()
        history = []
        for rid in request_ids:
            req = self.contract.functions.financingRequests(rid).call()
            history.append({
                "requestId": req[0],
                "invoiceKey": req[1].hex(),
                "institution": req[2],
                "amount": req[3],
                "status": req[4],
                "reason": req[5],
                "createdAt": req[6],
                "resolvedAt": req[7],
            })
        return history

    def get_invoice_capacity(self, invoice_key: str) -> dict:
        """Convenience wrapper returning remaining capacity and duplicate flag count."""
        invoice = self.get_invoice(invoice_key)
        return {
            "remainingCapacity": invoice["remainingCapacity"],
            "duplicateAttempts": invoice["duplicateAttempts"],
        }

    # ---------------------------------------------------------------------
    # Write helpers for Stage 2C / Stage 3C-1
    # ---------------------------------------------------------------------
    REJECT_REASON_MAP = {
        0: "NONE",
        1: "LIMIT_EXCEEDED",
        2: "INVOICE_FULLY_FINANCED",
    }

    def _decode_revert_reason(self, exc: Exception) -> str:
        """Extract a human-readable revert reason or custom error name."""
        if isinstance(exc, ContractCustomError):
            data = exc.data if hasattr(exc, "data") else None
            if isinstance(data, str) and data.startswith("0x") and len(data) >= 10:
                selector = data[:10].lower()
                for item in (self.abi or []):
                    if item.get("type") == "error":
                        sig = f"{item['name']}({','.join(i['type'] for i in item.get('inputs', []))})"
                        err_sel = "0x" + Web3.keccak(text=sig).hex()[:8].lower()
                        if err_sel == selector:
                            return item["name"]
            return str(exc)
        if isinstance(exc, ContractLogicError):
            return getattr(exc, "message", None) or str(exc)
        return str(exc)

    def _broadcast_tx(self, private_key: str, fn, *fn_args) -> str:
        """Estimate gas (+20% buffer), sign, and broadcast. Returns 0x-prefixed tx hash.
        Raises ContractRevertError if gas estimation reverts (without broadcasting).
        """
        account = self.web3.eth.account.from_key(private_key)
        call = fn(*fn_args)

        # Estimate gas before broadcasting; abort with ContractRevertError on revert
        try:
            estimated_gas = call.estimate_gas({"from": account.address})
        except (ContractCustomError, ContractLogicError, ValueError) as exc:
            raise ContractRevertError(self._decode_revert_reason(exc)) from exc
        except Exception as exc:
            err_lower = str(exc).lower()
            if "revert" in err_lower or "execution reverted" in err_lower:
                raise ContractRevertError(self._decode_revert_reason(exc)) from exc
            raise

        gas_limit = int(estimated_gas * 1.2)
        nonce = self.web3.eth.get_transaction_count(account.address, "pending")
        chain_id = self.web3.eth.chain_id

        tx = call.build_transaction({
            "from": account.address,
            "chainId": chain_id,
            "nonce": nonce,
            "gas": gas_limit,
        })

        signed = account.sign_transaction(tx)
        raw_hash = self.web3.eth.send_raw_transaction(signed.raw_transaction)
        tx_hex = raw_hash.hex()
        return tx_hex if tx_hex.startswith("0x") else "0x" + tx_hex

    def _wait_for_receipt(self, tx_hash: str, timeout: int = 60, poll_latency: float = 2.0):
        """Wait for receipt, returning the receipt or None on timeout."""
        try:
            return self.web3.eth.wait_for_transaction_receipt(
                tx_hash, timeout=timeout, poll_latency=poll_latency
            )
        except TimeExhausted:
            return None

    def _execute_and_confirm(
        self,
        bank_id: str,
        fn,
        *fn_args,
        on_broadcast: Optional[Callable[[str], None]] = None,
    ) -> dict:
        """Broadcast tx, invoke on_broadcast(tx_hash), wait for receipt, return status dict."""
        pk = self._get_private_key(bank_id)
        tx_hash = self._broadcast_tx(pk, fn, *fn_args)
        if on_broadcast is not None:
            on_broadcast(tx_hash)

        receipt = self._wait_for_receipt(tx_hash, timeout=60, poll_latency=2.0)
        if receipt is None:
            return {
                "tx_hash": tx_hash,
                "status": "PENDING_UNKNOWN",
                "block_number": None,
                "gas_used": None,
                "receipt": None,
            }

        rc_status = receipt["status"] if isinstance(receipt, dict) else receipt.status
        block_num = receipt["blockNumber"] if isinstance(receipt, dict) else receipt.blockNumber
        gas_used = receipt["gasUsed"] if isinstance(receipt, dict) else receipt.gasUsed
        status_str = "CONFIRMED" if int(rc_status) == 1 else "FAILED"
        return {
            "tx_hash": tx_hash,
            "status": status_str,
            "block_number": int(block_num) if block_num is not None else None,
            "gas_used": int(gas_used) if gas_used is not None else None,
            "receipt": receipt,
        }

    def _decode_event(self, event_name: str, receipt) -> list[dict]:
        """Decode logs for a given ABI event name from a receipt."""
        if receipt is None:
            return []
        try:
            event_obj = getattr(self.contract.events, event_name)
            processed = event_obj().process_receipt(receipt)
            return [dict(ev["args"]) for ev in processed]
        except Exception:
            return []

    def _get_private_key(self, bank_id: str) -> str:
        # DEMO-ONLY role selector — not authentication
        norm = (bank_id or "").strip().upper()
        if norm in ("A", "BANK_A"):
            if not settings.bank_a_private_key:
                raise RuntimeError("Bank A private key not configured")
            return settings.bank_a_private_key
        if norm in ("B", "BANK_B"):
            if not settings.bank_b_private_key:
                raise RuntimeError("Bank B private key not configured")
            return settings.bank_b_private_key
        raise ValueError("Invalid bank; expected 'BANK_A' or 'BANK_B'")

    @staticmethod
    def _to_hex(val) -> Optional[str]:
        if val is None:
            return None
        if isinstance(val, (bytes, bytearray)):
            return "0x" + val.hex()
        s = str(val)
        return s if s.startswith("0x") else "0x" + s

    def register_invoice(
        self,
        invoice_key: str,
        doc_hash: str,
        invoice_value: int,
        advance_rate_bps: int,
        bank_id: str,
        on_broadcast: Optional[Callable[[str], None]] = None,
    ) -> dict:
        fn = self.contract.functions.registerInvoice
        res = self._execute_and_confirm(
            bank_id,
            fn,
            self._bytes32(invoice_key),
            self._bytes32(doc_hash),
            invoice_value,
            advance_rate_bps,
            on_broadcast=on_broadcast,
        )
        receipt = res.pop("receipt", None)
        res["invoice_key"] = invoice_key
        res["max_financeable_cents"] = None
        if res["status"] == "CONFIRMED" and receipt is not None:
            events = self._decode_event("InvoiceRegistered", receipt)
            if events:
                ev = events[0]
                if "invoiceKey" in ev:
                    res["invoice_key"] = self._to_hex(ev["invoiceKey"])
                if "maxFinanceable" in ev:
                    res["max_financeable_cents"] = int(ev["maxFinanceable"])
        return res

    def request_financing(
        self,
        invoice_key: str,
        amount: int,
        bank_id: str,
        on_broadcast: Optional[Callable[[str], None]] = None,
    ) -> dict:
        fn = self.contract.functions.requestFinancing
        res = self._execute_and_confirm(
            bank_id,
            fn,
            self._bytes32(invoice_key),
            amount,
            on_broadcast=on_broadcast,
        )
        receipt = res.pop("receipt", None)
        res["request_id"] = None
        res["request_status"] = None
        res["reject_reason"] = None
        if res["status"] == "CONFIRMED" and receipt is not None:
            rejected = self._decode_event("FinancingRejected", receipt)
            if rejected:
                ev = rejected[0]
                res["request_id"] = int(ev["requestId"])
                res["request_status"] = "REJECTED_BY_CONTRACT"
                reason_code = int(ev.get("reason", 0))
                res["reject_reason"] = self.REJECT_REASON_MAP.get(reason_code, "NONE")
            else:
                requested = self._decode_event("FinancingRequested", receipt)
                if requested:
                    ev = requested[0]
                    res["request_id"] = int(ev["requestId"])
                    res["request_status"] = "PENDING"
                    res["reject_reason"] = "NONE"
        return res

    def approve_financing(
        self,
        request_id: int,
        bank_id: str,
        invoice_key: Optional[str] = None,
        on_broadcast: Optional[Callable[[str], None]] = None,
    ) -> dict:
        fn = self.contract.functions.approveFinancing
        res = self._execute_and_confirm(
            bank_id,
            fn,
            request_id,
            on_broadcast=on_broadcast,
        )
        receipt = res.pop("receipt", None)
        res["request_id"] = request_id
        res["total_financed_cents"] = None
        res["total_reserved_cents"] = None
        res["remaining_capacity_cents"] = None
        inv_key = invoice_key
        if res["status"] == "CONFIRMED" and receipt is not None:
            approved = self._decode_event("FinancingApproved", receipt)
            if approved:
                ev = approved[0]
                if "requestId" in ev:
                    res["request_id"] = int(ev["requestId"])
                if "invoiceKey" in ev:
                    inv_key = self._to_hex(ev["invoiceKey"])
            if inv_key:
                try:
                    inv = self.get_invoice(inv_key)
                    res["total_financed_cents"] = inv.get("totalFinanced")
                    res["total_reserved_cents"] = inv.get("totalReserved")
                    res["remaining_capacity_cents"] = inv.get("remainingCapacity")
                except Exception:
                    pass
        return res

    def reject_financing(
        self,
        request_id: int,
        bank_id: str,
        on_broadcast: Optional[Callable[[str], None]] = None,
    ) -> dict:
        fn = self.contract.functions.rejectFinancing
        res = self._execute_and_confirm(
            bank_id,
            fn,
            request_id,
            on_broadcast=on_broadcast,
        )
        receipt = res.pop("receipt", None)
        res["request_id"] = request_id
        res["request_status"] = None
        if res["status"] == "CONFIRMED" and receipt is not None:
            rejected = self._decode_event("FinancingRejectedByBank", receipt)
            if rejected:
                ev = rejected[0]
                if "requestId" in ev:
                    res["request_id"] = int(ev["requestId"])
                res["request_status"] = "REJECTED_BY_BANK"
        return res

    def flag_duplicate(
        self,
        invoice_key: str,
        new_doc_hash: str,
        similarity_bps: int,
        bank_id: str,
        on_broadcast: Optional[Callable[[str], None]] = None,
    ) -> dict:
        fn = self.contract.functions.flagDuplicateAttempt
        res = self._execute_and_confirm(
            bank_id,
            fn,
            self._bytes32(invoice_key),
            self._bytes32(new_doc_hash),
            similarity_bps,
            on_broadcast=on_broadcast,
        )
        receipt = res.pop("receipt", None)
        res["duplicate_attempts"] = None
        if res["status"] == "CONFIRMED" and receipt is not None:
            try:
                inv = self.get_invoice(invoice_key)
                res["duplicate_attempts"] = inv.get("duplicateAttempts")
            except Exception:
                pass
        return res

# Export a ready‑to‑use singleton for the router
blockchain = Blockchain()
