"""Outbound calling: Farmie dialling the farmer instead of the other way round.

Split from `farm/` on purpose. Everything in here talks to LiveKit and a SIP
trunk; the rules about *whether* to call, *whom*, and *what to say* live in
`farm/alerts.py`, `farm/subscribers.py` and `farm/callpolicy.py`, which have no
SDK dependency and can be tested without a network.
"""
