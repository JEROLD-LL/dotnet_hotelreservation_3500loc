using System;
using System.Collections.Generic;
using System.IO;
using HotelReservation.Domain;
using iTextSharp.text;
using iTextSharp.text.pdf;

namespace HotelReservation.Pdf
{
    public class InvoicePdfGenerator
    {
        private static readonly BaseColor Ink = new BaseColor(22, 19, 16);
        private static readonly BaseColor Navy = new BaseColor(28, 36, 46);
        private static readonly BaseColor Brass = new BaseColor(196, 163, 90);
        private static readonly BaseColor Cream = new BaseColor(243, 238, 230);
        private static readonly BaseColor Paper = new BaseColor(251, 248, 242);
        private static readonly BaseColor Muted = new BaseColor(111, 103, 94);
        private static readonly BaseColor Line = new BaseColor(217, 208, 196);

        public byte[] Generate(Invoice invoice, IList<InvoiceLineItem> lines, IList<Payment> payments)
        {
            MemoryStream outStream = new MemoryStream();
            Document document = new Document(PageSize.A4, 42, 42, 40, 48);
            try
            {
                PdfWriter.GetInstance(document, outStream);
                document.Open();
                Font brand = new Font(Font.FontFamily.TIMES_ROMAN, 18, Font.BOLD, Ink);
                Font kicker = new Font(Font.FontFamily.HELVETICA, 8, Font.BOLD, Brass);
                Font title = new Font(Font.FontFamily.TIMES_ROMAN, 13, Font.BOLD, Ink);
                Font label = new Font(Font.FontFamily.HELVETICA, 7, Font.BOLD, Muted);
                Font body = new Font(Font.FontFamily.HELVETICA, 10, Font.NORMAL, Ink);
                Font bodyBold = new Font(Font.FontFamily.HELVETICA, 10, Font.BOLD, Ink);
                Font small = new Font(Font.FontFamily.HELVETICA, 8, Font.NORMAL, Muted);
                Font headWhite = new Font(Font.FontFamily.HELVETICA, 8, Font.BOLD, BaseColor.WHITE);
                Font moneyFont = new Font(Font.FontFamily.HELVETICA, 10, Font.NORMAL, Ink);
                Font totalFont = new Font(Font.FontFamily.TIMES_ROMAN, 13, Font.BOLD, Ink);

                Reservation stay = invoice.Reservation;
                decimal remaining = Remaining(invoice, payments);

                PdfPTable letterhead = new PdfPTable(2);
                letterhead.WidthPercentage = 100;
                letterhead.SetWidths(new float[] { 1.4f, 1f });
                PdfPCell left = new PdfPCell();
                left.Border = Rectangle.NO_BORDER;
                left.AddElement(new Paragraph("STAFF FOLIO", kicker));
                left.AddElement(new Paragraph("Hotel Reservation System", brand));
                left.AddElement(new Paragraph("One property  ·  guest invoice", small));
                PdfPCell right = new PdfPCell();
                right.Border = Rectangle.NO_BORDER;
                right.HorizontalAlignment = Element.ALIGN_RIGHT;
                Paragraph folioNo = new Paragraph("Folio  #" + invoice.InvoiceId, title);
                folioNo.Alignment = Element.ALIGN_RIGHT;
                right.AddElement(folioNo);
                Paragraph status = new Paragraph(invoice.InvoiceStatus.ToString(), bodyBold);
                status.Alignment = Element.ALIGN_RIGHT;
                right.AddElement(status);
                Paragraph issued = new Paragraph("Issued  " + invoice.InvoiceDate.ToString("d MMMM yyyy"), small);
                issued.Alignment = Element.ALIGN_RIGHT;
                right.AddElement(issued);
                letterhead.AddCell(left);
                letterhead.AddCell(right);
                document.Add(letterhead);

                PdfPTable rule = new PdfPTable(1);
                rule.WidthPercentage = 100;
                rule.SpacingBefore = 8;
                rule.SpacingAfter = 14;
                PdfPCell bar = new PdfPCell(new Phrase(" "));
                bar.FixedHeight = 4;
                bar.BackgroundColor = Brass;
                bar.Border = Rectangle.NO_BORDER;
                rule.AddCell(bar);
                document.Add(rule);

                PdfPTable parties = new PdfPTable(2);
                parties.WidthPercentage = 100;
                parties.SpacingAfter = 14;
                parties.SetWidths(new float[] { 1f, 1f });
                parties.AddCell(Stack("BILLED TO",
                    stay.Guest.FullName,
                    stay.Guest.Email,
                    PhoneLine(stay),
                    stay.Guest.Address,
                    label, body, small));
                parties.AddCell(Stack("STAY",
                    "Room " + stay.Room.RoomNumber + "  ·  " + stay.Room.RoomType.Name,
                    stay.CheckInDate.ToString("d MMMM yyyy") + "  →  " + stay.CheckOutDate.ToString("d MMMM yyyy"),
                    "Reservation  #" + invoice.ReservationId,
                    "Tax  " + Percent(PricingBreakdown.TAX_RATE) + "   ·   invoice_id " + invoice.InvoiceId,
                    label, body, small));
                document.Add(parties);

                document.Add(SectionTitle("Charges", title));
                PdfPTable charges = new PdfPTable(4);
                charges.WidthPercentage = 100;
                charges.SetWidths(new float[] { 4.4f, 0.9f, 1.5f, 1.5f });
                charges.AddCell(HeadCell("Description", headWhite, Element.ALIGN_LEFT));
                charges.AddCell(HeadCell("Qty", headWhite, Element.ALIGN_CENTER));
                charges.AddCell(HeadCell("Unit", headWhite, Element.ALIGN_RIGHT));
                charges.AddCell(HeadCell("Amount", headWhite, Element.ALIGN_RIGHT));
                int i;
                for (i = 0; i < lines.Count; i++)
                {
                    InvoiceLineItem line = lines[i];
                    BaseColor row = (i % 2 == 0) ? Paper : Cream;
                    charges.AddCell(BodyCell(line.Description, body, Element.ALIGN_LEFT, row));
                    charges.AddCell(BodyCell(line.Quantity.ToString(), body, Element.ALIGN_CENTER, row));
                    charges.AddCell(BodyCell(Money(line.UnitPrice), moneyFont, Element.ALIGN_RIGHT, row));
                    charges.AddCell(BodyCell(Money(line.Amount), moneyFont, Element.ALIGN_RIGHT, row));
                }
                document.Add(charges);

                PdfPTable totals = new PdfPTable(2);
                totals.WidthPercentage = 42;
                totals.HorizontalAlignment = Element.ALIGN_RIGHT;
                totals.SpacingBefore = 10;
                totals.SpacingAfter = 16;
                AddTotalRow(totals, "Subtotal", Money(invoice.Subtotal), small, body, false);
                AddTotalRow(totals, "Tax", Money(invoice.TaxAmount), small, body, false);
                AddTotalRow(totals, "Total", Money(invoice.TotalAmount), label, totalFont, true);
                AddTotalRow(totals, "Balance due", Money(remaining), label, bodyBold, false);
                document.Add(totals);

                document.Add(SectionTitle("Payments", title));
                Paragraph payNote = new Paragraph("Only SUCCESSFUL payments reduce the balance.", small);
                payNote.SpacingAfter = 6;
                document.Add(payNote);

                int successful = 0;
                PdfPTable payTable = new PdfPTable(4);
                payTable.WidthPercentage = 100;
                payTable.SetWidths(new float[] { 2.2f, 1.2f, 1.4f, 2.2f });
                payTable.AddCell(HeadCell("When", headWhite, Element.ALIGN_LEFT));
                payTable.AddCell(HeadCell("Method", headWhite, Element.ALIGN_LEFT));
                payTable.AddCell(HeadCell("Amount", headWhite, Element.ALIGN_RIGHT));
                payTable.AddCell(HeadCell("Reference", headWhite, Element.ALIGN_LEFT));
                for (i = 0; i < payments.Count; i++)
                {
                    Payment payment = payments[i];
                    if (payment.PaymentStatus != PaymentStatus.SUCCESSFUL)
                    {
                        continue;
                    }
                    successful++;
                    BaseColor row = (successful % 2 == 0) ? Cream : Paper;
                    payTable.AddCell(BodyCell(payment.PaymentDate.ToString("d MMM yyyy, HH:mm"), body, Element.ALIGN_LEFT, row));
                    payTable.AddCell(BodyCell(payment.PaymentMethod, body, Element.ALIGN_LEFT, row));
                    payTable.AddCell(BodyCell(Money(payment.Amount), moneyFont, Element.ALIGN_RIGHT, row));
                    payTable.AddCell(BodyCell(payment.TransactionReference, small, Element.ALIGN_LEFT, row));
                }
                if (successful == 0)
                {
                    document.Add(new Paragraph("No SUCCESSFUL payments yet.", body));
                }
                else
                {
                    document.Add(payTable);
                }

                Paragraph foot = new Paragraph(
                    "Thank you for staying with us. This folio is generated at check-out and is not a second invoice.",
                    small);
                foot.SpacingBefore = 22;
                document.Add(foot);
                document.Close();
            }
            catch (System.Exception ex)
            {
                throw new InvalidOperationException("Could not write invoice PDF", ex);
            }
            return outStream.ToArray();
        }

        private PdfPCell Stack(string heading, string a, string b, string c, string d, Font kicker, Font body, Font small)
        {
            PdfPCell cell = new PdfPCell();
            cell.Border = Rectangle.BOX;
            cell.BorderColor = Line;
            cell.BackgroundColor = Paper;
            cell.Padding = 10;
            cell.PaddingBottom = 12;
            cell.AddElement(new Paragraph(heading, kicker));
            cell.AddElement(new Paragraph(Safe(a), body));
            if (!string.IsNullOrEmpty(b) && b.Trim().Length > 0)
            {
                cell.AddElement(new Paragraph(b, small));
            }
            if (!string.IsNullOrEmpty(c) && c.Trim().Length > 0)
            {
                cell.AddElement(new Paragraph(c, small));
            }
            if (!string.IsNullOrEmpty(d) && d.Trim().Length > 0)
            {
                cell.AddElement(new Paragraph(d, small));
            }
            return cell;
        }

        private Paragraph SectionTitle(string text, Font font)
        {
            Paragraph p = new Paragraph(text, font);
            p.SpacingBefore = 4;
            p.SpacingAfter = 6;
            return p;
        }

        private PdfPCell HeadCell(string text, Font font, int align)
        {
            PdfPCell cell = new PdfPCell(new Phrase(text, font));
            cell.BackgroundColor = Navy;
            cell.HorizontalAlignment = align;
            cell.Padding = 7;
            cell.Border = Rectangle.NO_BORDER;
            return cell;
        }

        private PdfPCell BodyCell(string text, Font font, int align, BaseColor bg)
        {
            PdfPCell cell = new PdfPCell(new Phrase(text == null ? "" : text, font));
            cell.BackgroundColor = bg;
            cell.HorizontalAlignment = align;
            cell.Padding = 7;
            cell.BorderColor = Line;
            cell.BorderWidth = 0.4f;
            return cell;
        }

        private void AddTotalRow(PdfPTable table, string name, string value, Font nameFont, Font valueFont, bool emphasize)
        {
            PdfPCell k = new PdfPCell(new Phrase(name, nameFont));
            PdfPCell v = new PdfPCell(new Phrase(value, valueFont));
            k.Border = Rectangle.NO_BORDER;
            v.Border = Rectangle.NO_BORDER;
            v.HorizontalAlignment = Element.ALIGN_RIGHT;
            k.Padding = 4;
            v.Padding = 4;
            if (emphasize)
            {
                k.BackgroundColor = Cream;
                v.BackgroundColor = Cream;
                k.PaddingTop = 7;
                v.PaddingTop = 7;
                k.PaddingBottom = 7;
                v.PaddingBottom = 7;
            }
            table.AddCell(k);
            table.AddCell(v);
        }

        private string Money(decimal amount)
        {
            return amount.ToString("0.00");
        }

        private string Percent(decimal rate)
        {
            return (rate * 100m).ToString("0.##") + "%";
        }

        private string PhoneLine(Reservation stay)
        {
            string phone = stay.Guest.Phone;
            if (string.IsNullOrEmpty(phone) || phone.Trim().Length == 0)
            {
                return "";
            }
            return phone;
        }

        private string Safe(string value)
        {
            return value == null ? "" : value;
        }

        private decimal Remaining(Invoice invoice, IList<Payment> payments)
        {
            decimal paid = 0m;
            int i;
            for (i = 0; i < payments.Count; i++)
            {
                Payment payment = payments[i];
                if (payment.PaymentStatus == PaymentStatus.SUCCESSFUL)
                {
                    paid = paid + payment.Amount;
                }
            }
            return PricingBreakdown.Round2(invoice.TotalAmount - paid);
        }
    }
}
