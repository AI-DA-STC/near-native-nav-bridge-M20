---
name: diagnose-wifi-dds
description: Diagnose a slow or dropping fleet link — router airtime, ALOHA dongle rate, dog power save, DDS discovery chatter, stray DDS destinations. Use when topics lag, rates drop or robots fall off.
---
Start from the memory notes `wifi-load-findings` and `aloha-wifi-drops`. Don't re-measure what they already settled.

Checks:
- Router: near-robots-5G is on ch 165, 20 MHz. Airtime matters more than throughput.
- ALOHA: USB dongle rate (MCS) and RSSI (`iw dev <if> link`).
- Dogs: `iw dev p2p0 get power_save`. Each dog's own AP also beacons on the same channel.
- DDS:
  - Dog-to-dog discovery. The iptables rule `dds-only-to-workstation` is not persistent.
  - Profiles that advertise 10.21.33.103.
  - rob_bag's SPDP leaking onto Wi-Fi.
- Workstation load: `frontend/server/net_dash.py` and the GUI's Fleet health tab.

Stay read-only. Pipe measurement scripts over SSH; write nothing to the robots. A different subnet mask or ROS_DOMAIN_ID per robot doesn't help.
