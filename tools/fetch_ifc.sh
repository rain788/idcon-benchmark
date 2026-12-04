#!/usr/bin/env bash
# Fetch the two IFC models of IdCon-IFC (CC BY 4.0, "BSI (2020) Duplex Apartment / Medical-Dental
# Test Files, buildingSMART International", https://github.com/buildingsmart-community/Community-Sample-Test-Files)
# at a pinned commit and check their SHA-256.  Files are unchanged; the importer derives graphs from them.
set -eu
cd "$(dirname "$0")/../experiment"
C=31eb1dd0a0406fb9ebf0ebd823b48e1ec95afc08
B="https://media.githubusercontent.com/media/buildingsmart-community/Community-Sample-Test-Files/$C/IFC%202.3.0.1%20(IFC%202x3)"
mkdir -p data/raw/ifc
curl -sSfL -o data/raw/ifc/Duplex_A_20110907.ifc "$B/Duplex%20Apartment/Duplex_A_20110907.ifc"
curl -sSfL -o data/raw/ifc/Clinic_Architectural.ifc "$B/Medical-Dental%20Clinic/Clinic_Architectural.ifc"
sha256sum -c <<SUMS
b347a2c8aa8fff6db896a4417a9c50c22ac0ccd7c5cfc22b99b8d29336c606ed  data/raw/ifc/Duplex_A_20110907.ifc
2ac970ce065ecac4e0c9e5f453a257169e90d0067f419b7e33533a64ef837880  data/raw/ifc/Clinic_Architectural.ifc
SUMS
