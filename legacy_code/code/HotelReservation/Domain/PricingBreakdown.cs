using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;

namespace HotelReservation.Domain
{
    public class PricingBreakdown
    {
        public static readonly decimal TAX_RATE = 0.10m;
        private List<decimal> nightRates;

        public PricingBreakdown()
        {
            this.nightRates = new List<decimal>();
        }

        public static decimal Round2(decimal value)
        {
            return Math.Round(value, 2, MidpointRounding.AwayFromZero);
        }

        public decimal NightlyRate { get; set; }
        public int Nights { get; set; }
        public decimal Subtotal { get; set; }
        public decimal TaxAmount { get; set; }
        public decimal TotalAmount { get; set; }

        public IList<decimal> NightRates
        {
            get { return new ReadOnlyCollection<decimal>(this.nightRates); }
        }

        public void SetNightRates(IList<decimal> values)
        {
            this.nightRates = new List<decimal>();
            if (values == null)
            {
                return;
            }
            int i;
            for (i = 0; i < values.Count; i++)
            {
                this.nightRates.Add(values[i]);
            }
        }

        public void AddNightRate(decimal nightRate)
        {
            this.nightRates.Add(nightRate);
        }
    }
}
