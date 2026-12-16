"""A small DPGF for the sample tender, written for the browser tests."""

import sys

from openpyxl import Workbook

book = Workbook()
sheet = book.active
sheet.title = "Lot 05"
for row in [
    ["LOT 05 MENUISERIES EXTERIEURES"],
    [],
    ["N°", "Désignation", "U", "Qté", "P.U. HT", "Montant HT"],
    ["2", "MENUISERIES PVC - LOGEMENTS"],
    [None, "Fenêtre 2 vantaux 1200 x 1350", "U", 24],
    [None, "Porte-fenêtre 2 vantaux 1400 x 2150", "U", 12],
    ["3", "MENUISERIES ALUMINIUM - HALL ET LOCAUX COMMUNS"],
    [None, "Porte d'entrée du hall", "U", 1],
]:
    sheet.append(row)
book.save(sys.argv[1])
