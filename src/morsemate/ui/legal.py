"""End-User Terms of Use, disclaimer and open-source credits (shared by splash and About)."""
from __future__ import annotations

ACCEPT_SENTENCE = ("By clicking 'Agree & Continue' (or 'OK'), you acknowledge that you have read, understood, "
                   "and agree to be legally bound by these Terms of Use.")

CREDITS_HTML = """
<p><b>With thanks to the creators and contributors of:</b></p>
<ul>
<li><b>e04</b> &mdash; <i>deepcw-engine</i> &amp; the <i>DeepCW</i> neural CW models (MIT), and <i>HamNoise</i> neural noise reduction (MIT)</li>
<li><b>The Hamlib Development Team</b> &mdash; original authors Frank Singleton (VK3FCS) and St&eacute;phane Fillod (F8CFE);
Nate Bargmann (N0NB), Mike Black (W9MDB), George Baltz (N3GB) and all Hamlib contributors (LGPL/GPL)</li>
<li><b>ONNX Runtime</b> (Microsoft, MIT)</li>
<li><b>Python</b> (Python Software Foundation)</li>
<li><b>PySide6 / Qt</b> (The Qt Company, LGPLv3)</li>
<li><b>NumPy</b> (NumPy developers, BSD)</li>
<li><b>SoundDevice / PortAudio</b> (Matthias Geier; Ross Bencina, Phil Burk et al., MIT)</li>
<li><b>PySerial</b> (Chris Liechti, BSD)</li>
<li><b>PyInstaller</b> and <b>Inno Setup</b> (Jordan Russell &amp; Martijn Laan)</li>
</ul>
"""

TERMS_HTML = f"""
<p><b>END-USER TERMS OF USE &amp; LIABILITY DISCLAIMER</b><br>
VU3INI MorseMate (the &ldquo;Software&rdquo;) &copy; Sasanka Boruah (VU3INI). Please read carefully.</p>

<p><b>1. Personal &amp; Amateur Radio Use Only.</b> The Software is licensed, not sold, strictly for personal,
non-commercial, educational and licensed amateur radio experimentation purposes. Any commercial use, resale,
sublicensing or use in safety-of-life, emergency-dispatch or other critical communications is not permitted.
Third-party open-source components remain subject to their own licences, which take precedence for those components.</p>

<p><b>2. Operator Responsibility &amp; Regulatory Compliance.</b> You are solely responsible for ensuring that you hold
a valid amateur radio licence issued by your national authority (for example WPC/ASOC in India, the FCC in the
United States, Ofcom in the United Kingdom, or the equivalent authority) and that every transmission complies with
all applicable frequency allocations, band plans, power limits, station identification rules, third-party traffic
rules and telecommunications laws <i>before</i> any RF signal is transmitted. You must remain in control of your
station at all times and must not leave the Software transmitting unattended.</p>

<p><b>3. No Warranty &amp; Limitation of Liability.</b> The Software is provided &ldquo;AS IS&rdquo; and &ldquo;AS
AVAILABLE&rdquo;, without warranty of any kind, express or implied, including without limitation warranties of
merchantability, fitness for a particular purpose, accuracy of decoded text, and non-infringement. To the maximum
extent permitted by law, Sasanka Boruah (VU3INI) assumes zero liability for any direct, indirect, incidental,
special or consequential loss or damage, including transceiver or amplifier damage, improper CAT/CI-V configuration,
RF exposure, unintended or stuck transmissions, interference, data loss, or regulatory violations, arising from the
use or misuse of, or inability to use, the Software. You are responsible for RF exposure compliance at your station.</p>

<p><b>4. Indemnity.</b> You agree to indemnify and hold harmless Sasanka Boruah (VU3INI) from any claim, penalty or
demand arising from your operation of your station or your breach of these Terms.</p>

<p><b>5. General.</b> If any provision is held unenforceable, the remaining provisions remain in effect. These Terms
are governed by the laws of India. Contact: hamvu3ini@gmail.com.</p>

<p><b>6. Binding Acceptance.</b> {ACCEPT_SENTENCE}</p>
"""
