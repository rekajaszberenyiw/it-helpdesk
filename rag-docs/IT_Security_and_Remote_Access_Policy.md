# IT Security & Remote Access Policy

## Remote Access & VPN Policy

### 1.1 VPN Client Configuration

All remote employees must use the company-approved Cisco AnyConnect VPN client. The VPN gateway address is `vpn.mycompany.com`. Employees must ensure that Split Tunneling is enabled in the client settings to maintain optimal performance.

To configure Split Tunneling:
1. Open the AnyConnect client
2. Go to Settings → Advanced → Split Tunneling
3. Select "On" and add the corporate network range: `10.0.0.0/8`
4. Save and reconnect

### 1.2 Common VPN Error Codes

| Error Code | Description | Resolution |
|------------|-------------|------------|
| 403 | Access Denied | Verify your certificate hasn't expired. Contact IT at ext. 4356. |
| 408 | Connection Timeout | Clear DNS cache with `ipconfig /flushdns` and reconnect. |
| 500 | Server Error | The VPN server may be undergoing maintenance. Wait 15 minutes and retry. |
| 901 | Certificate Expired | Request a new certificate via the IT Portal (it-portal.mycompany.com). |

### 1.3 VPN Usage Guidelines

- VPN connections must be disconnected when not actively working.
- Sharing VPN credentials is strictly prohibited and violates company policy.
- VPN sessions automatically timeout after 4 hours of inactivity.

---

## Password & MFA Guidelines

### 2.1 Password Requirements

All employee passwords must meet the following criteria:
- Minimum 12 characters
- At least one uppercase letter, one lowercase letter, one number, and one special character
- Must not contain the employee's name, employee ID, or common dictionary words

### 2.2 Password Rotation Policy

Passwords must be changed every 90 days. The Active Directory system will prompt users 14 days before expiration. To change your password:

1. Navigate to `mycompany.com/password-reset`
2. Enter your employee ID and current password
3. Set a new password meeting the requirements above
4. Confirm and complete MFA verification

### 2.3 Account Lockout & Unlock Procedure

After 5 failed login attempts, your Active Directory account will be locked for 30 minutes. If you are locked out:

1. Wait 30 minutes and try again, OR
2. Contact the Service Desk at ext. 4356 for immediate unlock
3. For repeated lockouts (3+ times per week), a mandatory password reset and security training is required

### 2.4 Multi-Factor Authentication (MFA)

MFA is mandatory for all employees. Supported MFA methods:
- Microsoft Authenticator app (recommended)
- SMS verification code
- Hardware token (YubiKey) for privileged accounts

To enroll in MFA: Visit `mycompany.com/mfa-setup` and follow the prompts.

---

## Admin Rights & Software Requests

### 3.1 Local Admin Rights Policy

Local administrator rights are restricted to IT staff and approved system administrators. Regular employees operate with standard user privileges.

If you require admin rights for a specific task:
1. Submit a request via the IT Portal (it-portal.mycompany.com)
2. Select "Admin Rights Request"
3. Provide justification and expected duration
4. Your manager and the CISO must approve the request

### 3.2 Software Installation Request Process

All software installations must go through the approved channel:

1. Check the Software Catalog on the IT Portal for pre-approved applications
2. If the software is listed, click "Request Installation"
3. If the software is NOT listed, submit a "New Software Request" with:
   - Software name and version
   - Business justification
   - Vendor license information
   - Expected number of users

### 3.3 CISO Approval Matrix

| Software Category | Required Approval | Review Time |
|-------------------|-------------------|-------------|
| Productivity (Office, Slack, etc.) | Manager | 1-2 business days |
| Development Tools (IDEs, Git) | Manager + IT Lead | 2-3 business days |
| Security-Sensitive (remote access, encryption) | Manager + CISO | 5-7 business days |
| Data Processing (analytics, ML) | Manager + CISO + Legal | 7-10 business days |

### 3.4 Prohibited Software

The following software categories are strictly prohibited on company devices:
- Peer-to-peer file sharing (BitTorrent, etc.)
- Unapproved remote access tools (TeamViewer, AnyDesk without IT approval)
- Cryptocurrency mining software
- Software with known security vulnerabilities (CVE-listed)

---

## Incident Reporting

### 4.1 Security Incident Classification

| Severity | Description | Response Time |
|----------|-------------|---------------|
| CRITICAL | Active breach, data exfiltration, ransomware | 15 minutes |
| HIGH | Phishing attempt, unauthorized access attempt | 1 hour |
| MEDIUM | Suspicious email, lost device | 4 hours |
| LOW | Policy violation, minor anomaly | 24 hours |

### 4.2 Reporting Procedure

All security incidents must be reported immediately to:
- Email: `security@mycompany.com`
- Phone: ext. 4399 (Security Operations Center)
- In-person: IT Security office, Building A, Room 101

Do NOT:
- Open suspicious attachments
- Click on unknown links
- Delete evidence (emails, files, logs)
- Attempt to investigate without notifying SecOps