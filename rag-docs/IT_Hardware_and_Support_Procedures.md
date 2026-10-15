# IT Hardware & Software Support Procedures

## Hardware Request & Fulfillment

### 1.1 Standard Hardware Catalog

The following hardware items are available for immediate request through the IT Portal:

| Item | Fulfillment Time | Approval Required |
|------|-----------------|-------------------|
| Monitor (24") | 3-5 business days | Manager |
| Keyboard/Mouse | 1-2 business days | None |
| Laptop (standard spec) | 5-7 business days | Manager + IT Lead |
| Docking Station | 2-3 business days | None |
| Headset | 1-2 business days | None |
| External Hard Drive | 2-3 business days | Manager |

### 1.2 Hardware Request Process

1. Log in to the IT Portal at `it-portal.mycompany.com`
2. Navigate to "Hardware Requests"
3. Select the desired item from the catalog
4. Provide a business justification (required for laptops and monitors)
5. Submit the request

### 1.3 Urgent Hardware Requests

For urgent hardware needs (e.g., broken laptop, emergency equipment):
1. Contact the Service Desk directly at ext. 4356
2. Provide your employee ID and describe the urgency
3. A manager approval is still required, but can be obtained via phone
4. Emergency fulfillment time: same-day (if stock available)

### 1.4 Hardware Return Procedure

When leaving the company or changing roles:
1. Return all company-issued hardware to the IT department
2. Complete the "Hardware Return Form" on the IT Portal
3. IT will verify the equipment and close the asset record
4. Failure to return hardware may result in charges to your final paycheck

---

## Software Support & Troubleshooting

### 2.1 Supported Software Versions

| Software | Supported Versions | End of Support |
|----------|-------------------|----------------|
| Microsoft Office | 2021, 365 | 2019 (EOL Oct 2025) |
| Chrome | Latest 2 versions | N/A (auto-update) |
| Slack | Latest | N/A (auto-update) |
| Visual Studio Code | Latest 2 versions | N/A (auto-update) |
| Python | 3.10, 3.11, 3.12 | 3.9 (EOL Jun 2025) |

### 2.2 Common Software Issues

#### Microsoft Office Activation Issues
1. Open any Office application
2. Go to File → Account
3. Click "Change License" → "Activate Product"
4. Sign in with your company credentials
5. If activation fails, contact IT at ext. 4356

#### Email Client (Outlook) Configuration
1. Open Outlook → File → Account Settings
2. Add your company email address
3. Server settings:
   - Incoming: `mail.mycompany.com` (Port 993, SSL)
   - Outgoing: `smtp.mycompany.com` (Port 587, TLS)
4. Authentication: Kerberos/SSO

### 2.3 Software Update Policy

- Automatic updates are enabled for all security-critical software
- Non-critical updates are deployed during the monthly maintenance window (last Sunday, 2:00-6:00 AM UTC)
- Employees will receive a 48-hour notification before major updates

---

## Printer & Peripheral Support

### 3.1 Printer Setup

#### Windows
1. Go to Settings → Devices → Printers & Scanners
2. Click "Add a printer"
3. Select your department printer from the list
4. Install drivers (automatic)
5. Print a test page

#### macOS
1. Go to System Preferences → Printers & Scanners
2. Click "+" to add a printer
3. Select your department printer from the network list
4. Click "Add"

### 3.2 Common Printer Issues

| Issue | Solution |
|-------|----------|
| Printer offline | Check network connection, restart printer |
| Paper jam | Follow on-screen instructions, replace tray |
| Poor print quality | Run printer cleaning cycle, replace toner |
| Driver errors | Reinstall printer driver from IT Portal |

### 3.3 Department Printers

| Department | Printer Name | Location |
|------------|-------------|----------|
| IT Support | IT-Floor1-BW | Building A, Floor 1 |
| Finance | FIN-Floor2-Color | Building B, Floor 2 |
| HR | HR-Floor3-BW | Building C, Floor 3 |
| Executive | EXEC-Lobby-Color | Building A, Lobby |

---

## Network Connectivity

### 4.1 Wi-Fi Networks

| Network Name | Purpose | Authentication |
|-------------|---------|----------------|
| MyCompany-Corp | Employees | Company SSO |
| MyCompany-Guest | Visitors | Temporary code (from reception) |
| MyCompany-IoT | Devices | MAC address whitelist |

### 4.2 Network Troubleshooting Steps

1. **Check physical connection**: Verify Ethernet cable is plugged in or Wi-Fi is connected
2. **Run network diagnostics**:
   - Windows: `ipconfig /all`, `ping 10.0.0.1`
   - macOS: `ifconfig`, `ping 10.0.0.1`
3. **Release and renew IP**:
   - Windows: `ipconfig /release` then `ipconfig /renew`
   - macOS: System Preferences → Network → Renew DHCP Lease
4. **Flush DNS cache**:
   - Windows: `ipconfig /flushdns`
   - macOS: `sudo dscacheutil -flushcache`
5. **Contact IT**: If steps 1-4 fail, contact Service Desk at ext. 4356

### 4.3 Network Access Control (NAC)

All devices connecting to the corporate network must:
- Have up-to-date antivirus software
- Have a valid security certificate
- Pass the NAC health check automatically upon connection
- Be registered in the IT asset management system

If your device fails the NAC check, you will be placed in a restricted network zone. Contact IT to resolve.