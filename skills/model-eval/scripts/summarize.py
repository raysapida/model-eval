#!/usr/bin/env python3
"""Rewrite EVALS_HOME/SUMMARY.md (model x task across every project) and print it.

usage: summarize.py
"""
import report

if __name__ == "__main__":
    print(report.write_summary())
