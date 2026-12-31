# Security

## Report a problem

Please report security problems privately through **Security > Report a vulnerability** in this GitHub repository, not in a public issue. Describe the steps and the effect. Do not include real data of other people.

Only the newest version receives fixes.

## How data is protected

**Accounts and sessions**
- Passwords: at least 10 characters, very common ones are refused, stored with Argon2id.
- Sessions: random tokens in an `HttpOnly`, `SameSite=Lax` cookie, with `Secure` and the `__Host-` prefix over HTTPS. The database holds only their hashes. Changing the password signs out all other devices.
- Changes need a CSRF token, and requests from other websites are refused.
- Limits on sign-in, registration, invitations, uploads, questions and calculations.

**Separation of workspaces**
- Every request loads records through the workspace in its address and the membership of the person. Records of other workspaces look exactly like missing ones.
- Foreign keys contain the workspace, so the database itself refuses links between workspaces.
- Roles: *viewer* reads, asks and exports, *analyst* also uploads and creates, *admin* also manages members and the AI key, *owner* can delete the workspace.
- Conversations with the assistant are visible only to the person who asked.

**Uploaded files**
- The type is checked by content, not by name or by what the browser claims.
- Files are stored under generated names. The original name is only shown.
- Nothing in a file is run: no macros, formulas or links. Excel files are unpacked with a size limit against ZIP bombs.
- Every import runs in its own process with a time and a memory limit.

**Output**
- Text from files is always shown as text. The content security policy forbids inline and foreign scripts.
- CSV exports put an apostrophe before text that a spreadsheet would run as a formula.
- Logs contain neither cell values, questions, query strings nor keys. Error messages hide internal details.

**Calculations**
- There is no SQL or code from users or AI models anywhere. Requests can only choose operations from a fixed list, with checked columns and values.

## AI providers

No provider is contacted unless an admin saves a key. Keys are encrypted (Fernet, AES-128 with HMAC) with a key derived from `ENCRYPTION_KEY`, and are never returned; admins see the last four characters.

| Sent to the provider | Option on (default) | Option off |
| --- | --- | --- |
| Your question and earlier questions of the conversation | yes | yes |
| Column names and types, number of rows and of different values | yes | yes |
| Value ranges and frequent category values | yes | no |
| Calculated results | yes | no |
| Rows of the file, names of files, datasets and workspaces, accounts of users | **never** | **never** |

Category values can be sensitive themselves, for example if a column contains names of people. Switch the option off for such data.

Text in files can try to give a model instructions. This is why a model has no tools, no access to data and no way to run anything. It can only fill in a checked form and write text, and sentences with unsupported numbers are removed. An interpretation can still be wrong or manipulated, so it is labelled as an interpretation.

## If you run a server

- Set `APP_ENV=production`, an `https://` address in `APP_URL`, and long random values for `ENCRYPTION_KEY` and the database password. Keep both out of the repository.
- Set `CLIENT_IP_HEADER` only behind a proxy that always overwrites this header.
- Set `ALLOW_REGISTRATION=false` if only invited people should have an account.
- Encrypt disks and backups: uploaded files are not encrypted by the app itself.

## Known limits

- No two-factor authentication, no single sign-on, and no confirmation of email addresses.
- The memory limit of imports is checked several times a second. A file could briefly use more.
- Sign-in attempts are limited for each address and account. An attacker with very many addresses is slowed down less.
- `CVE-2026-137940` in Pillow 13.0.0, a dependency of the PDF library, has no fixed version yet. It needs `ImageMath` and a crafted TIFF file. This app uses neither and never opens images from users. CI ignores only this one entry and should stop doing so once there is a fix.
- The app was checked by its author with automated tests and a code review. It has not had an independent penetration test.
