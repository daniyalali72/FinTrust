# FinTrust Live Demo Report — `20261128_040525`

- **Canonical Invoice Key:** `0x656c0c40942a981500f6420c8f4ef56886728b5ed30674ea30268263df32ec09`
- **Note:** All data is **SYNTHETIC DEMO DATA**. Similarity values and risk scores are computed by the **heuristic rule-based engine**, not a validated fraud model.

## On-Chain Actions

| Step | Action | Bank | Status | Block | Tx Hash | Explorer |
|---|---|---|---|---:|---|---|
| 3 | REGISTER | BANK_A | CONFIRMED | 61747271 | `0x36ab638679583bbf44ffa282b08bcaafe0550364194bf72c1031757c57f54d04` | [View](https://testnet.snowscan.xyz/tx/0x36ab638679583bbf44ffa282b08bcaafe0550364194bf72c1031757c57f54d04) |
| 4a | REQUEST_40K | BANK_A | CONFIRMED | 61747276 | `0x814672e86d2df96f5028aad5c5770f652db47e584ed3fe392440fef708dc2d8b` | [View](https://testnet.snowscan.xyz/tx/0x814672e86d2df96f5028aad5c5770f652db47e584ed3fe392440fef708dc2d8b) |
| 4b | APPROVE_40K | BANK_A | CONFIRMED | 61747278 | `0xff7b592dfb99bbc8e8ddea9c6e54d8f4eabe2d8772bce4075ab0edcbc9b50849` | [View](https://testnet.snowscan.xyz/tx/0xff7b592dfb99bbc8e8ddea9c6e54d8f4eabe2d8772bce4075ab0edcbc9b50849) |
| 5 | FLAG_DUPLICATE_03 | BANK_B | CONFIRMED | 61747281 | `0x53fd0105215b6a802266779521788594f22dddb4ab6efe67c14152d91ac7ef4e` | [View](https://testnet.snowscan.xyz/tx/0x53fd0105215b6a802266779521788594f22dddb4ab6efe67c14152d91ac7ef4e) |
| 6 | FLAG_DUPLICATE_04 | BANK_B | CONFIRMED | 61747284 | `0x2826b6377ccd212447c5ad88692cf1f8b3194dc341ea76dd33b4a6e5aff07736` | [View](https://testnet.snowscan.xyz/tx/0x2826b6377ccd212447c5ad88692cf1f8b3194dc341ea76dd33b4a6e5aff07736) |
| 7 | REQUEST_50K | BANK_B | CONFIRMED | 61747285 | `0x6a0b3f335ebbe52986c5ae90c24a4358feca66395f41b06599306ae9ad7db229` | [View](https://testnet.snowscan.xyz/tx/0x6a0b3f335ebbe52986c5ae90c24a4358feca66395f41b06599306ae9ad7db229) |
| 8a | REQUEST_30K | BANK_B | CONFIRMED | 61747288 | `0xc32f3a3190b12d84f00b47d7fdcd29389676244a09668999e9fdc7ee05994f4a` | [View](https://testnet.snowscan.xyz/tx/0xc32f3a3190b12d84f00b47d7fdcd29389676244a09668999e9fdc7ee05994f4a) |
| 8b | APPROVE_30K | BANK_B | CONFIRMED | 61747293 | `0x5ab79fcabc35295e36ff59c9197f0a5aea88bd8914035a9208c0506fa576f263` | [View](https://testnet.snowscan.xyz/tx/0x5ab79fcabc35295e36ff59c9197f0a5aea88bd8914035a9208c0506fa576f263) |

## Off-Chain Document Analysis

| File | Risk Score | Risk Level | Duplicate Type | Similarity |
|---|---:|---|---|---:|
| 01_original_INV-001.pdf | 40 | MEDIUM | SIMILAR | 0.850000 |
| 03_modified_number_INV-999.pdf | 65 | HIGH | SAME_FINGERPRINT | 1.000000 |
| 04_modified_amount_date.pdf | 59 | MEDIUM | SIMILAR | 0.955000 |

## Final On-Chain Assertions

| Assertion | Result | Expected | Actual |
|---|---|---|---|
| totalFinanced == 7000000 cents | **PASS** | `7000000` | `7000000` |
| remainingCapacity == 1000000 cents | **PASS** | `1000000` | `1000000` |
| duplicateAttempts == 2 | **PASS** | `2` | `2` |
| history statuses == [APPROVED, REJECTED_BY_CONTRACT, APPROVED] | **PASS** | `['APPROVED', 'REJECTED_BY_CONTRACT', 'APPROVED']` | `['APPROVED', 'REJECTED_BY_CONTRACT', 'APPROVED']` |
