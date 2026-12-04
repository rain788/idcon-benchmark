#!/usr/bin/env bash
# Build the IdCon D3 driver without CMake (same flags as the upstream CMakeLists).
set -e
cd "$(dirname "$0")"
OUT=${1:-../build/subgraphmatching}
mkdir -p "$OUT"
g++ -std=c++11 -O3 -Wall -march=native -pthread -I. -o "$OUT/IdConDriver.out" \
  matching/IdConDriver.cpp matching/FilterVertices.cpp matching/BuildTable.cpp matching/GenerateQueryPlan.cpp \
  matching/EvaluateQuery.cpp matching/GenerateFilteringPlan.cpp graph/graph.cpp \
  utility/graphoperations.cpp utility/commandparser.cpp utility/computesetintersection.cpp \
  utility/bitsetoperation.cpp utility/han/intersection_algos.cpp utility/han/utils/util.cpp
