using QuestPDF.Fluent;
using QuestPDF.Infrastructure;
using System.Collections.Generic;
using HotelReservation.Domain.Entities;
using HotelReservation.Domain.Enums;
using HotelReservation.Domain.Services;
using QuestPDF.Helpers;
using HotelReservation.Application.Billing.Pdf;
// NEW IMPORTS WILL BE ADDED HERE

namespace HotelReservation.Infrastructure.Services.Documents
{
    /// <summary>
    /// Renders the A4 guest folio PDF. Migrated from legacy HotelReservation.Pdf.InvoicePdfGenerator.
    /// Implements <see cref="IInvoicePdfGenerator"/>. <c>Generate</c> composes the folio from the Money, SectionTitle, HeadCell,
    /// BodyCell, AddTotalRow, Stack and Remaining helpers, with PhoneLine and Percent from InvoicePdfTextHelper and InvoicePdfFormatter.
    /// </summary>
    public sealed class InvoicePdfGenerator : IInvoicePdfGenerator
    {
        // Legacy: private static readonly BaseColor Navy = new BaseColor(28, 36, 46);
        private const string Navy = "#1C242E";

        // Horizontal alignment codes carried over from iTextSharp Element.ALIGN_LEFT / ALIGN_CENTER / ALIGN_RIGHT
        private const int AlignLeft = 0;
        private const int AlignCenter = 1;
        private const int AlignRight = 2;

        /// <summary>Legacy Line color (217, 208, 196) used for body cell borders.</summary>
        private const string LineColorHex = "#D9D0C4";

        /// <summary>Legacy body cell inner padding (cell.Padding = 7).</summary>
        private const float BodyCellPadding = 7;

        /// <summary>Legacy body cell border width (cell.BorderWidth = 0.4f).</summary>
        private const float BodyCellBorderWidth = 0.4f;

        // Legacy: private static readonly BaseColor Cream = new BaseColor(243, 238, 230);
        private const string CreamColorHex = "#F3EEE6";

        // Legacy: private static readonly BaseColor Paper = new BaseColor(251, 248, 242);
        private const string PaperColorHex = "#FBF8F2";

        /// <summary>Legacy Stack border width. Rectangle.BOX is set without an explicit BorderWidth, so the iTextSharp default (0.5pt) applies.</summary>
        private const float StackBorderWidth = 0.5f;

        /// <summary>Legacy Stack cell padding on all sides except the bottom (cell.Padding = 10).</summary>
        private const float StackPadding = 10;

        /// <summary>Legacy Stack bottom padding (cell.PaddingBottom = 12, which overrides the bottom side of cell.Padding = 10).</summary>
        private const float StackPaddingBottom = 12;

        /// <summary>Legacy Ink color (22, 19, 16) used for primary text.</summary>
        private const string InkColorHex = "#161310";

        /// <summary>Legacy Brass color (196, 163, 90) used for the letterhead kicker and the rule bar.</summary>
        private const string BrassColorHex = "#C4A35A";

        /// <summary>Legacy Muted color (111, 103, 94) used for labels and small text.</summary>
        private const string MutedColorHex = "#6F675E";

        /// <summary>White color (legacy BaseColor.WHITE) used for table header text.</summary>
        private const string WhiteColorHex = "#FFFFFF";

        /// <summary>Legacy Font.TIMES_ROMAN family, mapped to the QuestPDF serif family.</summary>
        private const string SerifFontFamily = "Times New Roman";

        /// <summary>Legacy Font.HELVETICA family, mapped to the QuestPDF sans-serif family.</summary>
        private const string SansFontFamily = "Arial";

        /// <summary>Legacy A4 document left and right margins (42pt each).</summary>
        private const float PageMarginHorizontal = 42;

        /// <summary>Legacy A4 document top margin (40pt).</summary>
        private const float PageMarginTop = 40;

        /// <summary>Legacy A4 document bottom margin (48pt).</summary>
        private const float PageMarginBottom = 48;

        // NEW CONSTANTS GO HERE

        // NEW ATTRIBUTES GO HERE

        /// <summary>
        /// Formats a monetary amount for display on the folio with two decimal places.
        /// Legacy: private string Money(decimal amount) => amount.ToString("0.00").
        /// </summary>
        /// <param name="amount">The amount to format.</param>
        /// <returns>The amount formatted with two decimal places.</returns>
        public string Money(decimal amount)
        {
            return amount.ToString("0.00");
        }

        /// <summary>
        /// Builds a section title element with 4pt space before and 6pt space after.
        /// Legacy: private Paragraph SectionTitle(string text, Font font) created a Paragraph with
        /// SpacingBefore = 4 and SpacingAfter = 6 (iText). QuestPDF has no Paragraph type, so the spacing
        /// maps to top/bottom padding of the text element.
        /// </summary>
        /// <param name="text">Section title text.</param>
        /// <param name="font">Text style applied to the title (replaces iText Font).</param>
        /// <returns>A composer that renders the section title into the container it is applied to.</returns>
        internal Action<IContainer> SectionTitle(string text, TextStyle font)
        {
            ArgumentNullException.ThrowIfNull(text);
            ArgumentNullException.ThrowIfNull(font);

            return container => container
                .PaddingTop(4)
                .PaddingBottom(6)
                .Text(text)
                .Style(font);
        }

        /// <summary>
        /// Builds a table header cell: navy background, 7pt padding, horizontal alignment from the
        /// legacy int code, header text rendered with the supplied font, and no border.
        /// Legacy: private PdfPCell HeadCell(string text, Font font, int align) created a PdfPCell(Phrase(text, font))
        /// with BackgroundColor = Navy, HorizontalAlignment = align, Padding = 7 and Border = NO_BORDER.
        /// QuestPDF table cells render without borders by default, so no border is applied here.
        /// Unrecognised alignment codes fall back to left alignment (iTextSharp default).
        /// </summary>
        /// <param name="text">Header text.</param>
        /// <param name="font">Text style applied to the header text (replaces iText Font).</param>
        /// <param name="align">Legacy Element.ALIGN_* code (0 = left, 1 = center, 2 = right).</param>
        /// <returns>A composer that renders the header cell into the table cell it is applied to.</returns>
        private static Action<IContainer> HeadCell(string text, TextStyle font, int align)
        {
            ArgumentNullException.ThrowIfNull(text);
            ArgumentNullException.ThrowIfNull(font);

            return container =>
            {
                IContainer padded = container.Background(Navy).Padding(7);

                IContainer aligned = align switch
                {
                    AlignLeft => padded.AlignLeft(),
                    AlignCenter => padded.AlignCenter(),
                    AlignRight => padded.AlignRight(),
                    _ => padded.AlignLeft()
                };

                aligned.Text(text).Style(font);
            };
        }

        /// <summary>
        /// Builds a bordered body table cell with a background, horizontal alignment, 7pt padding and the
        /// light "Line" border color. Null text is rendered as an empty string.
        /// Legacy: private PdfPCell BodyCell(string text, Font font, int align, BaseColor bg) created a PdfPCell
        /// over new Phrase(text ?? "", font), set BackgroundColor = bg, HorizontalAlignment = align, Padding = 7,
        /// BorderColor = Line and BorderWidth = 0.4f. QuestPDF has no PdfPCell, so the cell is returned as a
        /// composer that is applied to a table cell via Element(...).
        /// </summary>
        /// <param name="text">Cell text; null is rendered as an empty string.</param>
        /// <param name="font">Text style applied to the cell text (replaces iText Font).</param>
        /// <param name="align">Legacy iText Element alignment code: 0 = left, 1 = center, 2 = right. Unrecognised codes fall back to left (iTextSharp default).</param>
        /// <param name="background">Hex background color (replaces iText BaseColor); null leaves the background unset.</param>
        /// <returns>A composer that renders the body cell into the container it is applied to.</returns>
        /// <exception cref="ArgumentNullException">Thrown when <paramref name="font"/> is null.</exception>
        internal Action<IContainer> BodyCell(string? text, TextStyle font, int align, string? background)
        {
            ArgumentNullException.ThrowIfNull(font);

            return container =>
            {
                var styled = background is null ? container : container.Background(background);

                var aligned = align switch
                {
                    AlignLeft => styled.AlignLeft(),
                    AlignCenter => styled.AlignCenter(),
                    AlignRight => styled.AlignRight(),
                    _ => styled.AlignLeft()
                };

                aligned
                    .Border(BodyCellBorderWidth)
                    .BorderColor(LineColorHex)
                    .Padding(BodyCellPadding)
                    .Text(text ?? string.Empty)
                    .Style(font);
            };
        }

        /// <summary>
        /// Adds one label/value row to the folio totals table. The label cell is added first and the
        /// value cell second, both without visible borders. Emphasized rows get a cream background and
        /// 7pt top/bottom padding; other rows use 4pt padding on every side. The value cell is right aligned.
        /// Migrated from legacy private void AddTotalRow(PdfPTable table, string name, string value,
        /// Font nameFont, Font valueFont, bool emphasize) (iTextSharp). PdfPCell maps to a QuestPDF table cell
        /// container; NO_BORDER maps to QuestPDF's default (no border), so no border is applied.
        /// </summary>
        /// <param name="table">The totals table the row is appended to (replaces iText PdfPTable).</param>
        /// <param name="name">Row label text.</param>
        /// <param name="value">Row value text.</param>
        /// <param name="nameFont">Text style for the label (replaces iText Font).</param>
        /// <param name="valueFont">Text style for the value (replaces iText Font).</param>
        /// <param name="emphasize">When true, the row uses the cream background and taller top/bottom padding.</param>
        internal void AddTotalRow(TableDescriptor table, string name, string value, TextStyle nameFont, TextStyle valueFont, bool emphasize)
        {
            ArgumentNullException.ThrowIfNull(table);
            ArgumentNullException.ThrowIfNull(nameFont);
            ArgumentNullException.ThrowIfNull(valueFont);

            // Legacy: Padding = 4 on all sides; emphasized rows set PaddingTop = 7 and PaddingBottom = 7.
            var verticalPadding = emphasize ? 7f : 4f;

            // Legacy: PdfPCell k = new PdfPCell(new Phrase(name, nameFont)); table.AddCell(k) (added first).
            // Legacy Phrase tolerates null content (renders empty), so null maps to empty text.
            var keyCell = emphasize ? table.Cell().Background(CreamColorHex) : table.Cell();
            keyCell
                .PaddingHorizontal(4)
                .PaddingVertical(verticalPadding)
                .Text(name ?? string.Empty)
                .Style(nameFont);

            // Legacy: PdfPCell v = new PdfPCell(new Phrase(value, valueFont)); v.HorizontalAlignment = ALIGN_RIGHT; table.AddCell(v).
            var valueCell = emphasize ? table.Cell().Background(CreamColorHex) : table.Cell();
            valueCell
                .PaddingHorizontal(4)
                .PaddingVertical(verticalPadding)
                .AlignRight()
                .Text(value ?? string.Empty)
                .Style(valueFont);
        }

        /// <summary>
        /// Builds a bordered, paper-colored party/stay card for the folio header. The card renders a kicker heading,
        /// the primary value passed through <see cref="InvoicePdfTextHelper.Safe"/>, and up to three optional detail
        /// lines (b, c, d). Each optional line is rendered only when it is non-null and contains non-whitespace text.
        /// Legacy: private PdfPCell Stack(string heading, string a, string b, string c, string d, Font kicker, Font body, Font small)
        /// (iTextSharp). Rectangle.BOX border, BorderColor = Line, BackgroundColor = Paper, Padding = 10 and
        /// PaddingBottom = 12 are preserved. PdfPCell has no QuestPDF equivalent, so the card is returned as a composer
        /// that is applied to a table cell via Element(...). Each legacy AddElement(Paragraph) maps to a column item.
        /// </summary>
        /// <param name="heading">Kicker heading text (rendered as-is, as in the legacy Paragraph).</param>
        /// <param name="a">Primary value; rendered through the null-safe helper.</param>
        /// <param name="b">Optional first detail line; skipped when null, empty or whitespace.</param>
        /// <param name="c">Optional second detail line; skipped when null, empty or whitespace.</param>
        /// <param name="d">Optional third detail line; skipped when null, empty or whitespace.</param>
        /// <param name="kicker">Text style for the heading (replaces iText kicker Font).</param>
        /// <param name="body">Text style for the primary value (replaces iText body Font).</param>
        /// <param name="small">Text style for the optional detail lines (replaces iText small Font).</param>
        /// <returns>A composer that renders the card into the table cell it is applied to.</returns>
        /// <exception cref="ArgumentNullException">Thrown when <paramref name="kicker"/>, <paramref name="body"/> or <paramref name="small"/> is null.</exception>
        private static Action<IContainer> Stack(string heading, string a, string b, string c, string d, TextStyle kicker, TextStyle body, TextStyle small)
        {
            ArgumentNullException.ThrowIfNull(kicker);
            ArgumentNullException.ThrowIfNull(body);
            ArgumentNullException.ThrowIfNull(small);

            return container => container
                .Border(StackBorderWidth)
                .BorderColor(LineColorHex)
                .Background(PaperColorHex)
                .PaddingLeft(StackPadding)
                .PaddingRight(StackPadding)
                .PaddingTop(StackPadding)
                .PaddingBottom(StackPaddingBottom)
                .Column(column =>
                {
                    column.Item().Text(heading ?? string.Empty).Style(kicker);
                    column.Item().Text(InvoicePdfTextHelper.Safe(a)).Style(body);

                    if (!string.IsNullOrEmpty(b) && b.Trim().Length > 0)
                    {
                        column.Item().Text(b).Style(small);
                    }

                    if (!string.IsNullOrEmpty(c) && c.Trim().Length > 0)
                    {
                        column.Item().Text(c).Style(small);
                    }

                    if (!string.IsNullOrEmpty(d) && d.Trim().Length > 0)
                    {
                        column.Item().Text(d).Style(small);
                    }
                });
        }

        /// <summary>
        /// Returns the remaining balance shown on the folio: the invoice total minus the sum of all
        /// SUCCESSFUL payments, rounded with <see cref="PricingBreakdown.Round2"/>.
        /// Migrated from legacy private <c>InvoicePdfGenerator.Remaining(Invoice invoice, IList&lt;Payment&gt; payments)</c>.
        /// The legacy <c>payment.PaymentStatus == PaymentStatus.SUCCESSFUL</c> comparison is expressed through
        /// <see cref="StatusCodec.ParsePayment"/> because the persisted <c>Payment.PaymentStatusCode</c> is a string code.
        /// </summary>
        /// <param name="invoice">The invoice whose total amount is reduced by the successful payments.</param>
        /// <param name="payments">Payments recorded against the invoice.</param>
        /// <returns>The invoice total minus the successful payments, rounded to 2 decimal places.</returns>
        private static decimal Remaining(Invoice invoice, IList<Payment> payments)
        {
            decimal paid = 0m;
            int i;
            for (i = 0; i < payments.Count; i++)
            {
                Payment payment = payments[i];
                if (StatusCodec.ParsePayment(payment.PaymentStatusCode) == PaymentStatus.SUCCESSFUL)
                {
                    paid = paid + payment.Amount;
                }
            }
            return PricingBreakdown.Round2(invoice.TotalAmount - paid);
        }

        /// <summary>
        /// Renders the A4 guest folio PDF for an invoice and returns the document bytes.
        /// Migrated from legacy <c>HotelReservation.Pdf.InvoicePdfGenerator.Generate</c> (iTextSharp). The folio layout
        /// (letterhead, gold rule, parties and stay cards, charges, totals, payments and footer), the fonts, colours and
        /// margins, the alternating row colours, the SUCCESSFUL-only payment filter and the "No SUCCESSFUL payments yet."
        /// branch are kept identical to the legacy method. Any rendering failure is wrapped in an
        /// <see cref="InvalidOperationException"/> with the message "Could not write invoice PDF", as in the legacy catch block.
        /// </summary>
        /// <param name="invoice">The invoice being rendered; its reservation supplies guest and stay details.</param>
        /// <param name="lines">Invoice line items rendered in the Charges table, in order.</param>
        /// <param name="payments">Payments rendered in the Payments table; only SUCCESSFUL payments are shown.</param>
        /// <returns>The rendered PDF document as a byte array.</returns>
        /// <exception cref="InvalidOperationException">Thrown when the PDF could not be rendered.</exception>
        public byte[] Generate(Invoice invoice, IList<InvoiceLineItem> lines, IList<Payment> payments)
        {
            try
            {
                TextStyle brand = TextStyle.Default.FontFamily(SerifFontFamily).FontSize(18).Bold().FontColor(InkColorHex);
                TextStyle kicker = TextStyle.Default.FontFamily(SansFontFamily).FontSize(8).Bold().FontColor(BrassColorHex);
                TextStyle title = TextStyle.Default.FontFamily(SerifFontFamily).FontSize(13).Bold().FontColor(InkColorHex);
                TextStyle label = TextStyle.Default.FontFamily(SansFontFamily).FontSize(7).Bold().FontColor(MutedColorHex);
                TextStyle body = TextStyle.Default.FontFamily(SansFontFamily).FontSize(10).FontColor(InkColorHex);
                TextStyle bodyBold = TextStyle.Default.FontFamily(SansFontFamily).FontSize(10).Bold().FontColor(InkColorHex);
                TextStyle small = TextStyle.Default.FontFamily(SansFontFamily).FontSize(8).FontColor(MutedColorHex);
                TextStyle headWhite = TextStyle.Default.FontFamily(SansFontFamily).FontSize(8).Bold().FontColor(WhiteColorHex);
                TextStyle moneyFont = TextStyle.Default.FontFamily(SansFontFamily).FontSize(10).FontColor(InkColorHex);
                TextStyle totalFont = TextStyle.Default.FontFamily(SerifFontFamily).FontSize(13).Bold().FontColor(InkColorHex);

                // Legacy: Reservation stay = invoice.Reservation; (a missing reservation fails inside the legacy try block)
                Reservation stay = invoice.Reservation
                    ?? throw new InvalidOperationException("Invoice reservation is required to render the folio.");
                decimal remaining = Remaining(invoice, payments);

                // Legacy: the Payments loop skips every payment whose status is not SUCCESSFUL and counts the rest.
                List<Payment> successfulPayments = new List<Payment>();
                for (int p = 0; p < payments.Count; p++)
                {
                    Payment payment = payments[p];
                    if (StatusCodec.ParsePayment(payment.PaymentStatusCode) != PaymentStatus.SUCCESSFUL)
                    {
                        continue;
                    }
                    successfulPayments.Add(payment);
                }

                byte[] pdfBytes = Document.Create(document =>
                {
                    document.Page(page =>
                    {
                        // Legacy: new Document(PageSize.A4, 42, 42, 40, 48)
                        page.Size(PageSizes.A4);
                        page.MarginLeft(PageMarginHorizontal);
                        page.MarginRight(PageMarginHorizontal);
                        page.MarginTop(PageMarginTop);
                        page.MarginBottom(PageMarginBottom);

                        page.Content().Column(column =>
                        {
                            // Letterhead: legacy PdfPTable(2) with widths 1.4 / 1, both cells without border.
                            column.Item().Table(letterhead =>
                            {
                                letterhead.ColumnsDefinition(columns =>
                                {
                                    columns.RelativeColumn(1.4f);
                                    columns.RelativeColumn(1f);
                                });

                                letterhead.Cell().Column(left =>
                                {
                                    left.Item().Text("STAFF FOLIO").Style(kicker);
                                    left.Item().Text("Hotel Reservation System").Style(brand);
                                    left.Item().Text("One property  ·  guest invoice").Style(small);
                                });

                                letterhead.Cell().Column(right =>
                                {
                                    right.Item().AlignRight().Text("Folio  #" + invoice.InvoiceId).Style(title);
                                    right.Item().AlignRight().Text(StatusCodec.ParseInvoice(invoice.InvoiceStatusCode).ToString()).Style(bodyBold);
                                    right.Item().AlignRight().Text("Issued  " + invoice.InvoiceDate.ToString("d MMMM yyyy")).Style(small);
                                });
                            });

                            // Gold rule bar: legacy PdfPTable(1), SpacingBefore 8, SpacingAfter 14, FixedHeight 4, Brass background.
                            column.Item().PaddingTop(8).PaddingBottom(14).Height(4).Background(BrassColorHex);

                            // Parties: legacy PdfPTable(2) with SpacingAfter 14 holding the "BILLED TO" and "STAY" cards.
                            column.Item().PaddingBottom(14).Table(parties =>
                            {
                                parties.ColumnsDefinition(columns =>
                                {
                                    columns.RelativeColumn(1f);
                                    columns.RelativeColumn(1f);
                                });

                                parties.Cell().Element(Stack("BILLED TO",
                                    stay.Guest.FirstName + " " + stay.Guest.LastName,
                                    stay.Guest.Email,
                                    InvoicePdfTextHelper.PhoneLine(stay),
                                    stay.Guest.Address,
                                    label, body, small));

                                parties.Cell().Element(Stack("STAY",
                                    "Room " + stay.Room.RoomNumber + "  ·  " + stay.Room.RoomType.Name,
                                    stay.CheckInDate.ToString("d MMMM yyyy") + "  →  " + stay.CheckOutDate.ToString("d MMMM yyyy"),
                                    "Reservation  #" + invoice.ReservationId,
                                    "Tax  " + InvoicePdfFormatter.Percent(PricingBreakdown.TAX_RATE) + "   ·   invoice_id " + invoice.InvoiceId,
                                    label, body, small));
                            });

                            // Charges: legacy section title followed by a PdfPTable(4) with widths 4.4 / 0.9 / 1.5 / 1.5.
                            column.Item().Element(SectionTitle("Charges", title));
                            column.Item().Table(charges =>
                            {
                                charges.ColumnsDefinition(columns =>
                                {
                                    columns.RelativeColumn(4.4f);
                                    columns.RelativeColumn(0.9f);
                                    columns.RelativeColumn(1.5f);
                                    columns.RelativeColumn(1.5f);
                                });

                                charges.Cell().Element(HeadCell("Description", headWhite, AlignLeft));
                                charges.Cell().Element(HeadCell("Qty", headWhite, AlignCenter));
                                charges.Cell().Element(HeadCell("Unit", headWhite, AlignRight));
                                charges.Cell().Element(HeadCell("Amount", headWhite, AlignRight));

                                for (int i = 0; i < lines.Count; i++)
                                {
                                    InvoiceLineItem line = lines[i];
                                    string row = (i % 2 == 0) ? PaperColorHex : CreamColorHex;
                                    charges.Cell().Element(BodyCell(line.Description, body, AlignLeft, row));
                                    charges.Cell().Element(BodyCell(line.Quantity.ToString(), body, AlignCenter, row));
                                    charges.Cell().Element(BodyCell(Money(line.UnitPrice), moneyFont, AlignRight, row));
                                    charges.Cell().Element(BodyCell(Money(line.Amount), moneyFont, AlignRight, row));
                                }
                            });

                            // Totals: legacy PdfPTable(2) with WidthPercentage 42, right aligned, SpacingBefore 10, SpacingAfter 16.
                            column.Item().PaddingTop(10).PaddingBottom(16).AlignRight().Width(214).Table(totals =>
                            {
                                totals.ColumnsDefinition(columns =>
                                {
                                    columns.RelativeColumn(1f);
                                    columns.RelativeColumn(1f);
                                });

                                AddTotalRow(totals, "Subtotal", Money(invoice.Subtotal), small, body, false);
                                AddTotalRow(totals, "Tax", Money(invoice.TaxAmount), small, body, false);
                                AddTotalRow(totals, "Total", Money(invoice.TotalAmount), label, totalFont, true);
                                AddTotalRow(totals, "Balance due", Money(remaining), label, bodyBold, false);
                            });

                            // Payments: section title, note, then either the SUCCESSFUL payments table or the empty-state paragraph.
                            column.Item().Element(SectionTitle("Payments", title));
                            column.Item().PaddingBottom(6).Text("Only SUCCESSFUL payments reduce the balance.").Style(small);

                            if (successfulPayments.Count == 0)
                            {
                                column.Item().Text("No SUCCESSFUL payments yet.").Style(body);
                            }
                            else
                            {
                                column.Item().Table(payTable =>
                                {
                                    payTable.ColumnsDefinition(columns =>
                                    {
                                        columns.RelativeColumn(2.2f);
                                        columns.RelativeColumn(1.2f);
                                        columns.RelativeColumn(1.4f);
                                        columns.RelativeColumn(2.2f);
                                    });

                                    payTable.Cell().Element(HeadCell("When", headWhite, AlignLeft));
                                    payTable.Cell().Element(HeadCell("Method", headWhite, AlignLeft));
                                    payTable.Cell().Element(HeadCell("Amount", headWhite, AlignRight));
                                    payTable.Cell().Element(HeadCell("Reference", headWhite, AlignLeft));

                                    for (int j = 0; j < successfulPayments.Count; j++)
                                    {
                                        Payment payment = successfulPayments[j];
                                        // Legacy: successful counter starts at 1, Cream on even counts, Paper otherwise.
                                        string row = ((j + 1) % 2 == 0) ? CreamColorHex : PaperColorHex;
                                        payTable.Cell().Element(BodyCell(payment.PaymentDate.ToString("d MMM yyyy, HH:mm"), body, AlignLeft, row));
                                        payTable.Cell().Element(BodyCell(payment.PaymentMethod, body, AlignLeft, row));
                                        payTable.Cell().Element(BodyCell(Money(payment.Amount), moneyFont, AlignRight, row));
                                        payTable.Cell().Element(BodyCell(payment.TransactionReference, small, AlignLeft, row));
                                    }
                                });
                            }

                            // Footer: legacy Paragraph with SpacingBefore 22.
                            column.Item().PaddingTop(22).Text("Thank you for staying with us. This folio is generated at check-out and is not a second invoice.").Style(small);
                        });
                    });
                }).GeneratePdf();

                return pdfBytes;
            }
            catch (Exception ex)
            {
                throw new InvalidOperationException("Could not write invoice PDF", ex);
            }
        }

        // NEW METHODS GO HERE
    }
}
